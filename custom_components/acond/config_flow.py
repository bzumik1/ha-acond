"""Configure an ACOND heat pump over Modbus TCP."""

import re
from ipaddress import ip_address
from typing import Any, override

import probatio
from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_DEVICE_ID, CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)
from modbus_connection import ModbusError, ModbusTcpParams

from .const import (
    CASCADE_DEVICE_ID,
    COMPRESSOR_REGISTERS,
    CONF_COMPRESSOR_UNITS,
    CONF_CONTROLS_ENABLED,
    CONF_PROFILE,
    DEFAULT_DEVICE_ID,
    DEFAULT_PORT,
    DEFAULT_PROFILE,
    DOMAIN,
    MANUFACTURER,
    CompressorUnits,
)
from .protocol import PROFILES, READ_ONLY_PROFILES, AcondDevice, AcondError

_ENDPOINT_KEYS = (CONF_HOST, CONF_PORT, CONF_DEVICE_ID)

_CONNECTION_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): TextSelector(),
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): NumberSelector(
            NumberSelectorConfig(min=1, max=65535, mode=NumberSelectorMode.BOX)
        ),
        probatio.Required(CONF_DEVICE_ID, default=DEFAULT_DEVICE_ID): NumberSelector(
            NumberSelectorConfig(min=1, max=247, mode=NumberSelectorMode.BOX)
        ),
        probatio.Required(CONF_PROFILE, default=DEFAULT_PROFILE): SelectSelector(
            SelectSelectorConfig(
                options=list(PROFILES),
                translation_key=CONF_PROFILE,
            )
        ),
    }
)


def _normalize_host(value: str) -> str | None:
    """Canonicalize IP literals and DNS names without resolving them."""
    host = value.strip()
    try:
        return str(ip_address(host))
    except ValueError:
        pass

    host = host.removesuffix(".").lower()
    if len(host) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        return None
    return host


class AcondConfigFlow(ConfigFlow, domain=DOMAIN):
    """Check the register map before saving connection settings."""

    VERSION = 1

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> AcondOptionsFlow:
        """Configure optional controls and measurements."""
        return AcondOptionsFlow()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connect to a heat pump for the first time."""
        return await self._async_connection_step(user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update an existing heat pump's connection or register profile."""
        return await self._async_connection_step(
            user_input, self._get_reconfigure_entry()
        )

    async def _async_connection_step(
        self, user_input: dict[str, Any] | None, entry: ConfigEntry | None = None
    ) -> ConfigFlowResult:
        """Validate both initial and replacement endpoints the same way."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(user_input)
            errors = await self._async_validate(data)
            if not errors:
                if entry is not None:
                    options = dict(entry.options)
                    # A different endpoint may be a different physical heat pump.
                    if data[CONF_PROFILE] in READ_ONLY_PROFILES or any(
                        data[key] != entry.data[key] for key in _ENDPOINT_KEYS
                    ):
                        options[CONF_CONTROLS_ENABLED] = False
                        options.pop(CONF_COMPRESSOR_UNITS, None)
                    return self.async_update_reload_and_abort(
                        entry, data_updates=data, options=options
                    )
                return self.async_create_entry(title=MANUFACTURER, data=data)

        return self.async_show_form(
            step_id="reconfigure" if entry else "user",
            data_schema=self.add_suggested_values_to_schema(
                _CONNECTION_SCHEMA, user_input or (entry.data if entry else None)
            ),
            errors=errors,
        )

    async def _async_validate(self, data: dict[str, Any]) -> dict[str, str]:
        """Validate the endpoint and read the selected profile without writing."""
        if (host := _normalize_host(data[CONF_HOST])) is None:
            return {CONF_HOST: "invalid_host"}
        data[CONF_HOST] = host
        for key in (CONF_PORT, CONF_DEVICE_ID):
            if not data[key].is_integer():
                return {key: "invalid_integer"}
            data[key] = int(data[key])

        if data[CONF_DEVICE_ID] == CASCADE_DEVICE_ID:
            return {CONF_DEVICE_ID: "reserved_unit"}

        endpoint = {key: data[key] for key in _ENDPOINT_KEYS}
        self._async_abort_entries_match(endpoint)
        params = ModbusTcpParams(host=host, port=data[CONF_PORT])
        try:
            async with async_get_temporary_unit(
                self.hass, params, data[CONF_DEVICE_ID]
            ) as unit:
                await AcondDevice(unit, profile=data[CONF_PROFILE]).read()
        except HomeAssistantError:
            return {"base": "connection_conflict"}
        except ModbusError:
            return {"base": "cannot_connect"}
        except AcondError as err:
            if isinstance(err.__cause__, (ModbusError, OSError)):
                return {"base": "cannot_connect"}
            return {"base": "invalid_profile"}

        # Another flow may have configured this unit while we waited for I/O.
        self._async_abort_entries_match(endpoint)
        return {}


class AcondOptionsFlow(OptionsFlowWithReload):
    """Reload the entry when controls or measurement options change."""

    # Home Assistant caches options support for the lifetime of an entry.
    # Check the active profile and the original form context on every submit.
    _original: tuple[dict[str, Any], dict[str, Any]] | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer read-only monitoring by default."""
        entry = self.config_entry
        if entry.data[CONF_PROFILE] in READ_ONLY_PROFILES:
            return self.async_abort(reason="read_only_profile")
        context = (dict(entry.data), dict(entry.options))
        if user_input is not None:
            if self._original != context:
                return self.async_abort(reason="entry_changed")
            return self.async_create_entry(data=user_input)

        self._original = context
        fields: dict[probatio.Required, BooleanSelector | SelectSelector] = {
            probatio.Required(
                CONF_CONTROLS_ENABLED,
                default=entry.options.get(CONF_CONTROLS_ENABLED, False),
            ): BooleanSelector(),
        }
        # The configured profile can be automatic or the entry may be unloaded.
        coordinator = getattr(entry, "runtime_data", None)
        if coordinator is not None and COMPRESSOR_REGISTERS.issubset(
            coordinator.data.inputs
        ):
            fields[
                probatio.Required(
                    CONF_COMPRESSOR_UNITS,
                    default=entry.options.get(
                        CONF_COMPRESSOR_UNITS, CompressorUnits.RAW
                    ),
                )
            ] = SelectSelector(
                SelectSelectorConfig(
                    options=list(CompressorUnits),
                    translation_key=CONF_COMPRESSOR_UNITS,
                )
            )
        return self.async_show_form(step_id="init", data_schema=probatio.Schema(fields))
