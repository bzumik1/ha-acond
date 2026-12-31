"""Coordinate polling and control of one ACOND heat pump."""

import logging
from asyncio import Lock, sleep
from collections.abc import Awaitable, Callable
from datetime import timedelta
from functools import partial
from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from modbus_connection import ModbusConnectionError

from .const import CONF_CONTROLS_ENABLED, DOMAIN, MANUFACTURER, SELECTABLE_MODES
from .protocol import AcondDevice, AcondError, Snapshot

_LOGGER = logging.getLogger(__name__)
SCAN_INTERVAL = timedelta(seconds=5)
# Only HA controls with documented effective feedback can issue commands.
_FEEDBACK = {40001: 30001, 40003: 30003, 40005: 30005, 40007: 30015, 40008: 30008}
_MODE_CODES = {name: code for code, name in SELECTABLE_MODES.items()}

type AcondConfigEntry = ConfigEntry[AcondCoordinator]


class AcondCoordinator(DataUpdateCoordinator[Snapshot]):
    """Share one consistent register snapshot between all platforms."""

    config_entry: AcondConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: AcondConfigEntry, device: AcondDevice
    ) -> None:
        """Initialize the heat pump."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=SCAN_INTERVAL,
            always_update=False,
        )
        self.device = device
        self._command_lock = Lock()
        # The documented registers expose no immutable hardware identifier.
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer=MANUFACTURER,
            name=entry.title,
        )

    @property
    def controls_enabled(self) -> bool:
        """Allow commands only after explicit opt-in."""
        return (
            self.data is not None
            and self.data.profile in ("legacy", "extended")
            and 30015 in self.data.inputs
            and 40007 in self.data.holding
            and self.config_entry.options.get(CONF_CONTROLS_ENABLED) is True
        )

    @override
    async def _async_update_data(self) -> Snapshot:
        """Poll the heat pump and let Home Assistant handle retries and recovery."""
        try:
            return await self.device.read()
        except AcondError as err:
            if isinstance(err.__cause__, (ModbusConnectionError, OSError)):
                raise UpdateFailedUnreachable(
                    translation_domain=DOMAIN, translation_key="unreachable"
                ) from err
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="read_failed"
            ) from err

    async def async_write(self, address: int, value: int) -> None:
        """Write one setpoint or regulation choice and verify its effective value."""
        if address not in _FEEDBACK:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_command"
            )
        await self._async_command(
            partial(self.device.write, address, value), _FEEDBACK[address], value
        )

    async def async_set_mode(self, mode: str) -> None:
        """Check the panel mode code independently of the command bit field."""
        if mode not in _MODE_CODES:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_command"
            )
        await self._async_command(
            partial(self.device.set_mode, mode), 30014, _MODE_CODES[mode]
        )

    async def _async_command(
        self, command: Callable[[], Awaitable[None]], feedback: int, expected: int
    ) -> None:
        """Serialize each write with its readback across all HA platforms."""
        async with self._command_lock:
            if not self.controls_enabled:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="controls_disabled"
                )
            try:
                await command()
            except ValueError as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="invalid_command"
                ) from err
            except AcondError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="write_failed"
                ) from err

            # PLC application can lag behind FC06. Retry only fresh reads.
            for delay in (0, 0.5, 1.5):
                if delay:
                    await sleep(delay)
                previous = self.data
                await self.async_refresh()
                if not self.last_update_success or self.data is previous:
                    break
                if self.data.inputs.get(feedback) == expected:
                    return

        if feedback in (30014, 30015):
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="option_unconfirmed"
            )
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=(
                "room_target_unconfirmed"
                if feedback in (30001, 30003)
                else "target_unconfirmed"
            ),
            translation_placeholders={"temperature": str(expected / 10)},
        )
