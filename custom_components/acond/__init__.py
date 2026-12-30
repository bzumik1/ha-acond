"""Integrate ACOND heat pumps over Modbus TCP."""

from homeassistant.components.modbus import async_get_unit
from homeassistant.const import CONF_DEVICE_ID, CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers import entity_registry as er
from modbus_connection import ModbusTcpParams

from .const import CASCADE_DEVICE_ID, CONF_CONTROLS_ENABLED, CONF_PROFILE, DOMAIN
from .coordinator import AcondConfigEntry, AcondCoordinator
from .protocol import AcondDevice

# Only these ACOND-owned controls can be retired on opt-out.
_CONTROL_KEYS: dict[str, set[str]] = {
    Platform.CLIMATE: {"room_1", "room_2"},
    Platform.NUMBER: {"manual_return_temperature"},
    Platform.SELECT: {"mode", "regulation"},
    Platform.WATER_HEATER: {"dhw"},
}
PLATFORMS = (Platform.BINARY_SENSOR, Platform.SENSOR, *_CONTROL_KEYS)


async def async_setup_entry(hass: HomeAssistant, entry: AcondConfigEntry) -> None:
    """Acquire an entry-scoped Modbus unit and validate the first snapshot."""
    if entry.data[CONF_DEVICE_ID] == CASCADE_DEVICE_ID:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="reserved_unit"
        )

    params = ModbusTcpParams(host=entry.data[CONF_HOST], port=entry.data[CONF_PORT])
    try:
        unit = async_get_unit(hass, entry, params, entry.data[CONF_DEVICE_ID])
    except HomeAssistantError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="connection_conflict"
        ) from err

    device = AcondDevice(unit, profile=entry.data[CONF_PROFILE])
    coordinator = AcondCoordinator(hass, entry, device)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    if entry.options.get(CONF_CONTROLS_ENABLED) is False:
        _async_remove_unused_controls(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: AcondConfigEntry) -> None:
    """Unload platforms before Home Assistant releases the shared connection."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


@callback
def _async_remove_unused_controls(hass: HomeAssistant, entry: AcondConfigEntry) -> None:
    """Retire only uncustomized controls after an explicit opt-out."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            entity.platform != DOMAIN
            or entity.translation_key not in _CONTROL_KEYS.get(entity.domain, set())
            or entity.unique_id != f"{entry.entry_id}_{entity.translation_key}"
        ):
            continue
        # Keep user-assigned IDs and preferences reserved while controls are off.
        if (
            entity.disabled_by not in (None, er.RegistryEntryDisabler.INTEGRATION)
            or (
                not entity.disabled
                and (
                    entity.translation_key == "room_2"
                    or entry.pref_disable_new_entities
                )
            )
            or entity.aliases != [er.COMPUTED_NAME]
            or any(
                (
                    entity.name,
                    entity.icon,
                    entity.area_id,
                    entity.categories,
                    entity.labels,
                    entity.hidden_by,
                    entity.options,
                    entity.device_class,
                )
            )
            or entity.entity_id != registry.async_regenerate_entity_id(entity)
        ):
            continue
        registry.async_remove(entity.entity_id)
