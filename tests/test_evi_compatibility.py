"""Compatibility with the 8 EVI MH running the CP1018 controller."""

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from modbus_connection.mock import MockModbusUnit, ReadEvent, WriteEvent
from pytest_homeassistant.common import MockConfigEntry

pytestmark = pytest.mark.parametrize("entry_data", ["legacy"], indirect=True)

POLL = [ReadEvent("input", 0, 18), ReadEvent("holding", 0, 12)]
READINGS = {
    "sensor.indoor_target_1": "23.5",
    "sensor.indoor_temperature_1": "22.9",
    "sensor.dhw_target": "45.0",
    "sensor.dhw_temperature": "43.5",
    "sensor.return_target": "45.0",
    "sensor.return_temperature": "43.9",
    "sensor.outdoor_temperature": "4.6",
    "sensor.outlet_temperature": "50.8",
    "sensor.mode": "heat_pump",
    "sensor.regulation": "acondtherm",
    "binary_sensor.enabled": "on",
    "binary_sensor.running": "on",
    "binary_sensor.fault": "off",
    "binary_sensor.dhw_heating": "on",
    "binary_sensor.circulation_1": "on",
    "binary_sensor.defrosting": "off",
    "binary_sensor.backup_heating": "off",
    "binary_sensor.summer_mode": "off",
    "binary_sensor.cooling": "off",
}
OPTIONAL = {
    "sensor.indoor_target_2",
    "sensor.indoor_temperature_2",
    "sensor.solar_temperature",
    "sensor.pool_temperature",
    "sensor.pool_target",
    "sensor.brine_temperature",
    "sensor.heartbeat",
    "binary_sensor.circulation_2",
    "binary_sensor.solar_circulation",
    "binary_sensor.pool_circulation",
    "binary_sensor.brine_circulation",
}


@pytest.fixture(autouse=True)
def measured_snapshot(evi_unit: MockModbusUnit) -> None:
    """Replay the measured words before entry setup, retaining the zero padding."""
    inputs = (235, 229, 200, 0, 450, 435, 27, 450, 439)
    inputs += (46, 0, 0, 300, 1, 0, 65535, 114, 508)
    holding = (235, 0, 200, 0, 450, 2, 0, 450, 0, 0, 0, 300)
    evi_unit.input.update(enumerate(inputs))
    evi_unit.holding.update(enumerate(holding))


async def test_legacy_defaults(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
    entity_ids: dict[str, str],
    entity_registry: er.EntityRegistry,
) -> None:
    """Keep the original enabled IDs and exclude even disabled modern entities."""
    coordinator = setup_entry.runtime_data
    assert coordinator.data.profile == "legacy"
    assert not coordinator.controls_enabled
    assert evi_unit.read_events == POLL
    assert set(entity_ids) == READINGS.keys() | OPTIONAL
    for key, entity_id in entity_ids.items():
        entry = entity_registry.async_get(entity_id)
        if key in OPTIONAL:
            assert entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION
            continue
        assert entry.unique_id == f"{setup_entry.entry_id}_{key.split('.')[1]}"
        assert hass.states.get(entity_id).state == READINGS[key], key

    await coordinator.async_refresh()
    assert evi_unit.read_events == POLL * 2
    assert not writes


@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_legacy_readback(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
    entity_ids: dict[str, str],
    entity_registry: er.EntityRegistry,
) -> None:
    """Keep the original controls and never probe extensions during readback."""
    controls = {
        "climate.room_1",
        "water_heater.dhw",
        "select.mode",
        "select.regulation",
        "number.manual_return_temperature",
    }
    assert set(entity_ids) == READINGS.keys() | OPTIONAL | controls | {"climate.room_2"}
    for key in controls:
        entry = entity_registry.async_get(entity_ids[key])
        assert entry.disabled_by is None
        assert entry.unique_id == f"{setup_entry.entry_id}_{key.split('.')[1]}"
    assert entity_registry.async_get(entity_ids["climate.room_2"]).disabled_by

    assert evi_unit.read_events == POLL
    evi_unit.on_write(lambda event: evi_unit.input.update({0: event.values[0]}))
    await setup_entry.runtime_data.async_write(40001, 230)
    assert evi_unit.read_events == POLL * 2
    assert hass.states.get(entity_ids["sensor.indoor_target_1"]).state == "23.0"
    await setup_entry.runtime_data.async_refresh()
    assert evi_unit.read_events == POLL * 3
