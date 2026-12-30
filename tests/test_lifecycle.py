"""Integration lifecycle tests using Home Assistant's shared Modbus connection."""

from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from homeassistant.components.modbus.connection import async_get_connection_info
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from modbus_connection import (
    IllegalDataAddressError,
    ModbusProtocolError,
    ModbusTimeoutError,
)
from modbus_connection.mock import MockModbusConnection, MockModbusUnit, WriteEvent
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed


async def test_read_only_by_default(
    writes: list[WriteEvent],
    setup_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Expose one device, with no control entities or write access by default."""
    entry_id = setup_entry.entry_id
    device = device_registry.async_get_device_by_identifier(
        ("acond", entry_id), entry_id
    )
    assert device is not None
    assert device.manufacturer == "ACOND"
    entities = er.async_entries_for_config_entry(entity_registry, entry_id)
    assert {entity.domain for entity in entities} == {"sensor", "binary_sensor"}
    assert {entity.device_id for entity in entities} == {device.id}
    for entity in entities:
        assert entity.unique_id == f"{entry_id}_{entity.translation_key}"
        assert entity.has_entity_name
    assert setup_entry.runtime_data.data.profile == "legacy"
    with pytest.raises(ServiceValidationError) as err:
        await setup_entry.runtime_data.async_write(40001, 210)
    assert err.value.translation_key == "controls_disabled"
    assert not writes


@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
@pytest.mark.parametrize("error", [ModbusTimeoutError(), ModbusProtocolError()])
async def test_poll_failure_and_recovery(
    hass: HomeAssistant,
    entity_ids: dict[str, str],
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
    error: Exception,
) -> None:
    """A failed poll makes all platforms unavailable until a complete refresh."""
    evi_unit.input[14] = 2  # Manual regulation makes the return target available.
    await setup_entry.runtime_data.async_refresh()
    keys = (
        "sensor.outdoor_temperature",
        "binary_sensor.running",
        "climate.room_1",
        "water_heater.dhw",
        "select.mode",
        "number.manual_return_temperature",
    )
    before = {key: hass.states.get(entity_ids[key]).state for key in keys}
    assert STATE_UNAVAILABLE not in before.values()
    evi_unit.fail_requests(error)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await hass.async_block_till_done()
    for key in keys:
        assert hass.states.get(entity_ids[key]).state == STATE_UNAVAILABLE

    evi_unit.fail_requests(None)
    evi_unit.input[9] = 65536 - 42
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5))
    await hass.async_block_till_done()
    assert {key: hass.states.get(entity_ids[key]).state for key in keys} == {
        **before,
        "sensor.outdoor_temperature": "-4.2",
    }


async def test_unload_stops_polling(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
    evi_unit: MockModbusUnit,
) -> None:
    """Unloading the last consumer releases its connection and scheduled updates."""
    entry_id = setup_entry.entry_id
    (info,) = async_get_connection_info(hass)
    assert info.connected
    assert info.units == {entry_id: [1]}
    assert await hass.config_entries.async_unload(entry_id)
    await hass.async_block_till_done()
    assert setup_entry.state is ConfigEntryState.NOT_LOADED
    assert not mock_connection.connected
    assert not async_get_connection_info(hass)
    evi_unit.read_events.clear()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=1))
    await hass.async_block_till_done()
    assert not evi_unit.read_events


@pytest.fixture
def short_map(evi_unit: MockModbusUnit) -> None:
    """Stop after the first seven inputs and six holding registers."""
    evi_unit.fail_read(7, IllegalDataAddressError(2), register_type="input")
    evi_unit.fail_read(6, IllegalDataAddressError(2))


@pytest.mark.usefixtures("short_map")
@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_short_map(
    entity_ids: dict[str, str], setup_entry: MockConfigEntry, writes: list[WriteEvent]
) -> None:
    """Missing mode and regulation feedback suppresses dependent controls."""
    assert "sensor.dhw_temperature" in entity_ids
    assert "sensor.outlet_temperature" not in entity_ids
    assert {key.split(".")[0] for key in entity_ids} == {"sensor", "binary_sensor"}
    with pytest.raises(ServiceValidationError) as err:
        await setup_entry.runtime_data.async_write(40005, 430)
    assert err.value.translation_key == "controls_disabled"
    assert not writes


@pytest.fixture
def spaced_map(evi_unit: MockModbusUnit) -> None:
    """Supply v1.3 measurements at the 2018 controller's even wire offsets."""
    evi_unit.input.update({0: 210, 2: 212, 4: 190, 6: 184, 8: 440, 10: 401, 12: 3})
    evi_unit.holding.update({0: 210, 2: 0, 4: 190, 6: 0, 8: 440, 10: 1})


@pytest.mark.usefixtures("spaced_map")
@pytest.mark.parametrize("entry_data", ["v13"], indirect=True)
@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_v13_remains_read_only(
    hass: HomeAssistant, entity_ids: dict[str, str], setup_entry: MockConfigEntry
) -> None:
    """Even a saved opt-in must not enable writes on the old register layout."""
    assert not setup_entry.runtime_data.controls_enabled
    assert {key.split(".")[0] for key in entity_ids} == {"sensor", "binary_sensor"}
    assert {key for key in entity_ids if key.startswith("binary_sensor.")} == {
        "binary_sensor.enabled",
        "binary_sensor.running",
        "binary_sensor.fault",
    }
    assert hass.states.get(entity_ids["binary_sensor.running"]).state == "on"
    assert hass.states.get(entity_ids["sensor.indoor_temperature_1"]).state == "21.2"
    assert hass.states.get(entity_ids["sensor.dhw_temperature"]).state == "40.1"


@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_revoke_controls(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    entity_ids: dict[str, str],
    mock_transport: MagicMock,
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
) -> None:
    """Opting out reloads the same device, withdrawing access to stale controls."""
    old_coordinator = setup_entry.runtime_data
    room_id = entity_ids["climate.room_1"]
    assert hass.states.get(room_id).state == "heat"
    # HA disposes of a shared connection when its last entry unloads.
    replacement = MockModbusConnection()
    unit = replacement.for_unit(1)
    unit.input.update(evi_unit.input)
    unit.holding.update(evi_unit.holding)
    unit.on_write(writes.append)
    mock_transport.return_value = replacement
    flow = await hass.config_entries.options.async_init(setup_entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"controls_enabled": False}
    )
    await hass.async_block_till_done()
    assert setup_entry.state is ConfigEntryState.LOADED
    assert setup_entry.runtime_data is not old_coordinator
    assert not setup_entry.runtime_data.controls_enabled
    assert hass.states.get(entity_ids["sensor.indoor_temperature_1"]).state == "23.1"
    room = hass.states.get(room_id)
    assert room is None or room.state == STATE_UNAVAILABLE
    with pytest.raises(ServiceValidationError) as err:
        await old_coordinator.async_set_mode("off")
    assert err.value.translation_key == "controls_disabled"
    assert not writes


async def test_shared_gateway(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
    evi_unit: MockModbusUnit,
    entity_registry: er.EntityRegistry,
    writes: list[WriteEvent],
) -> None:
    """A second unit on the same connection has independent controls and lifetime."""
    other = MockConfigEntry(
        domain="acond",
        title="ACOND",
        data={**setup_entry.data, "device_id": 7},
        options={"controls_enabled": True},
    )
    unit = mock_connection.for_unit(7)
    unit.input.update(evi_unit.input)
    unit.holding.update(evi_unit.holding)
    unit.input[1] = 192
    other_writes: list[WriteEvent] = []
    unit.on_write(other_writes.append)
    unit.on_write(lambda event: unit.input.update({0: 225}))
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done()
    (info,) = async_get_connection_info(hass)
    assert info.units == {setup_entry.entry_id: [1], other.entry_id: [7]}
    room_id = entity_registry.async_get_entity_id(
        "climate", "acond", f"{other.entry_id}_room_1"
    )
    assert room_id is not None
    assert hass.states.get(room_id).attributes["current_temperature"] == 19.2
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": room_id, "temperature": 22.5},
        blocking=True,
    )
    assert other_writes == [WriteEvent("holding", 0, [225], 6)]
    assert not writes
    assert await hass.config_entries.async_unload(other.entry_id)
    await hass.async_block_till_done()
    (info,) = async_get_connection_info(hass)
    assert info.connected
    assert info.units == {setup_entry.entry_id: [1]}
