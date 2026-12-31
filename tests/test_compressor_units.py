"""Verify opt-in units for the model-dependent input registers."""

from unittest.mock import MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from modbus_connection.mock import MockModbusConnection, MockModbusUnit, WriteEvent
from pytest_homeassistant.common import MockConfigEntry

from custom_components.acond.sensor import SENSORS

_CAPACITY = ("heat_pump_capacity_limit", "heat_pump_capacity")
_SPEED = ("compressor_speed_limit", "compressor_speed")


@pytest.fixture
def extended_unit(evi_unit: MockModbusUnit) -> MockModbusUnit:
    """Supply readings valid for either interpretation."""
    for offset in range(20, 24):
        evi_unit.fail_read(offset, None, register_type="input")
    evi_unit.input.update({19: 6000, 23: 3250})
    return evi_unit


async def test_compressor_options(
    hass: HomeAssistant,
    extended_unit: MockModbusUnit,
    setup_entry: MockConfigEntry,
    mock_transport: MagicMock,
    entity_registry: er.EntityRegistry,
    entity_ids: dict[str, str],
    writes: list[WriteEvent],
) -> None:
    """Switch interpretations with HA reloads and keep each history separate."""
    entry_id = setup_entry.entry_id
    for key in ("compressor_limit_raw", "compressor_actual_raw"):
        raw = entity_registry.async_get(entity_ids[f"sensor.{key}"])
        assert raw.unique_id == f"{entry_id}_{key}"
        assert raw.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        assert raw.unit_of_measurement is None
    assert all(f"sensor.{key}" not in entity_ids for key in (*_CAPACITY, *_SPEED))

    previous = "raw"
    previous_ids: set[str] = set()
    for selection, keys, unit in (
        ("capacity", _CAPACITY, "W"),
        ("rpm", _SPEED, "rpm"),
        ("raw", (), None),
    ):
        extended_unit.read_events.clear()
        form = await hass.config_entries.options.async_init(entry_id)
        assert form["data_schema"]({}) == {
            "controls_enabled": False,
            "compressor_units": previous,
        }
        assert not extended_unit.read_events

        connection = MockModbusConnection()
        next_unit = connection.for_unit(1)
        next_unit.input.update(extended_unit.input)
        next_unit.holding.update(extended_unit.holding)
        next_unit.on_write(writes.append)
        mock_transport.return_value = connection
        result = await hass.config_entries.options.async_configure(
            form["flow_id"], {"compressor_units": selection}
        )
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert setup_entry.state is ConfigEntryState.LOADED
        assert not setup_entry.runtime_data.controls_enabled
        assert not writes

        for entity_id in previous_ids:
            state = hass.states.get(entity_id)
            assert state is None or state.state == STATE_UNAVAILABLE
        for index, key in enumerate(keys):
            entity_id = entity_registry.async_get_entity_id(
                "sensor", "acond", f"{entry_id}_{key}"
            )
            assert entity_id and entity_id not in previous_ids
            previous_ids.add(entity_id)
            state = hass.states.get(entity_id)
            assert state.state == ("6000", "3250")[index]
            assert state.attributes["unit_of_measurement"] == unit
            assert state.attributes.get("device_class") == (
                "power" if unit == "W" else None
            )
            assert state.attributes.get("state_class") == (None, "measurement")[index]
        previous = selection
        extended_unit = next_unit


@pytest.mark.parametrize("entry_data", ["legacy", "auto"], indirect=True)
@pytest.mark.parametrize("config_entry", [{"compressor_units": "rpm"}], indirect=True)
async def test_legacy_options(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
) -> None:
    """Even a stored interpretation must not expose EVI padding."""
    evi_unit.read_events.clear()
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    assert result["data_schema"]({}) == {"controls_enabled": False}
    assert not evi_unit.read_events
    assert all(f"sensor.{key}" not in entity_ids for key in (*_CAPACITY, *_SPEED))


@pytest.mark.usefixtures("extended_unit")
@pytest.mark.parametrize("missing", [30020, 30024])
async def test_incomplete_register_pair(
    hass: HomeAssistant, setup_entry: MockConfigEntry, missing: int
) -> None:
    """A partial snapshot must not offer an interpretation of the pair."""
    del setup_entry.runtime_data.data.inputs[missing]
    form = await hass.config_entries.options.async_init(setup_entry.entry_id)
    assert form["data_schema"]({}) == {"controls_enabled": False}


@pytest.mark.usefixtures("mock_transport", "extended_unit")
@pytest.mark.parametrize(
    "config_entry",
    [{"controls_enabled": True, "compressor_units": "capacity"}],
    indirect=True,
)
@pytest.mark.parametrize("port", [502, 1502])
async def test_reconfigure_units(
    hass: HomeAssistant, config_entry: MockConfigEntry, port: int
) -> None:
    """Carry the unit selection forward only for the same endpoint."""
    config_entry.add_to_hass(hass)
    form = await config_entry.start_reconfigure_flow(hass)
    data = {**config_entry.data, "port": port, "profile": "extended"}
    assert "compressor_units" not in form["data_schema"](data)
    with patch.object(hass.config_entries, "async_reload"):
        result = await hass.config_entries.flow.async_configure(form["flow_id"], data)
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    if port == 502:
        assert config_entry.options == {
            "controls_enabled": True,
            "compressor_units": "capacity",
        }
    else:
        assert config_entry.options == {"controls_enabled": False}


@pytest.mark.parametrize(
    ("key", "low", "high"),
    [
        ("heat_pump_capacity_limit", 2000, 20000),
        ("heat_pump_capacity", 0, 20000),
        ("compressor_speed_limit", 0, 7000),
        ("compressor_speed", 0, 7000),
    ],
)
def test_input_limits(key: str, low: int, high: int) -> None:
    """Use the documented FC04 ranges, including zero speed and idle output."""
    sensor = next(item for item in SENSORS if item.key == key)
    assert sensor.decode((low - 1) & 0xFFFF) is None
    assert sensor.decode(low) == low
    assert sensor.decode(high) == high
    assert sensor.decode(high + 1) is None
