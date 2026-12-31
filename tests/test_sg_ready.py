"""SG Ready registers from AC-Z008/009/010-EN (7 April 2026)."""

import pytest
from homeassistant.const import STATE_UNAVAILABLE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from modbus_connection import IllegalDataAddressError
from modbus_connection.mock import MockModbusUnit, WriteEvent
from pytest_homeassistant.common import MockConfigEntry

from custom_components.acond.protocol import AcondDevice, AcondError

FLAGS = ("binary_sensor.sg1", "binary_sensor.sg2", "binary_sensor.sg_modbus_enabled")
DIAGNOSTICS = (
    *FLAGS,
    "sensor.sg_type",
    "sensor.sg_power_limit",
    "sensor.sg_percentage_limit",
)
TYPES = ["legacy", "zero_power", "power_limit", "percentage_limit"]


def _modern_map(unit: MockModbusUnit, inputs: int, holding: int) -> None:
    """Expose the modern blocks except reserved input 30022."""
    for offset in range(20, inputs):
        if offset != 21:
            unit.fail_read(offset, None, register_type="input")
    for offset in range(20, holding):
        unit.fail_read(offset, None)
    unit.input[26] = 1520


@pytest.fixture
def sg_unit(evi_unit: MockModbusUnit) -> MockModbusUnit:
    """Supply distinct effective and commanded limits."""
    _modern_map(evi_unit, 79, 24)
    evi_unit.input.update({6: 0xE011, 76: 2, 77: 125, 78: 65})
    evi_unit.holding.update({5: 0x2002, 21: 3, 22: 1000, 23: 100})
    return evi_unit


async def test_zero_padding(sg_unit: MockModbusUnit) -> None:
    """Only an explicit 2026 map can distinguish idle SG banks from padding."""
    sg_unit.input.update({76: 0, 77: 0, 78: 0})
    sg_unit.holding.update({21: 0, 22: 0, 23: 0})
    for profile in ("auto", "extended"):
        data = await AcondDevice(sg_unit, profile).read()
        assert max(data.inputs) == 30076 and max(data.holding) == 40021

    sg_unit.read_events.clear()
    data = await AcondDevice(sg_unit, "v2026").read()
    assert data.inputs.keys() == set(range(30001, 30080)) - {30022}
    assert data.holding.keys() == set(range(40001, 40025))
    assert sum(event.count for event in sg_unit.read_events) == 78 + 24

    for bank, offset in ((sg_unit.input, 77), (sg_unit.holding, 22)):
        bank[offset] = 1000
        data = await AcondDevice(sg_unit).read()
        assert max(data.inputs) == 30079 and max(data.holding) == 40024
        bank[offset] = 0


@pytest.mark.parametrize(
    ("bank", "offset"), [("input", 75), ("holding", 20), ("input", 78), ("holding", 23)]
)
async def test_incomplete_map(sg_unit: MockModbusUnit, bank: str, offset: int) -> None:
    """Require both modern endpoints and both complete SG banks."""
    sg_unit.fail_read(offset, IllegalDataAddressError(), register_type=bank)
    data = await AcondDevice(sg_unit).read()
    assert 30027 in data.inputs
    assert max(data.inputs) < 30077 and max(data.holding) < 40022


@pytest.mark.parametrize("bank", ["input", "holding"])
@pytest.mark.parametrize(("index", "invalid"), [(0, 4), (1, 1001), (2, 101)])
async def test_invalid_sg_bank(
    sg_unit: MockModbusUnit, bank: str, index: int, invalid: int
) -> None:
    """One implausible word rules out both SG banks for auto discovery."""
    if bank == "input":
        sg_unit.input[76 + index] = invalid
    else:
        sg_unit.holding[21 + index] = invalid
    device = AcondDevice(sg_unit)
    data = await device.read()
    assert max(data.inputs) == 30076 and max(data.holding) == 40021
    with pytest.raises(ValueError, match="unavailable"):
        await device.write(40001, 220)


@pytest.mark.parametrize(("profile", "flags"), [("auto", 0xC000), ("v2026", 0xE000)])
async def test_sg_commands(
    sg_unit: MockModbusUnit, writes: list[WriteEvent], profile: str, flags: int
) -> None:
    """Keep live SG and stable flags, strip acknowledgement and forbid SG writes."""
    device = AcondDevice(sg_unit, profile)
    data = await device.read()
    assert data.inputs[30079] == 65 and data.holding[40024] == 100
    for address in (40022, 40023, 40024):
        with pytest.raises(ValueError):
            await device.write(address, 1)
    sg_unit.holding[5] = flags | 0x1C0 | 0x20 | 2
    await device.set_mode("auto")
    assert writes == [WriteEvent("holding", 5, [flags | 0x1C0 | 1], 6)]


@pytest.mark.parametrize("mode", [0xE000, 0xE003, 0xE202, 0xF002])
async def test_invalid_feedback(
    sg_unit: MockModbusUnit, writes: list[WriteEvent], mode: int
) -> None:
    """SG support never authorizes empty/multiple modes or reserved flags."""
    device = AcondDevice(sg_unit)
    await device.read()
    sg_unit.holding[5] = mode
    with pytest.raises(ValueError):
        await device.set_mode("auto")
    await device.read()
    with pytest.raises(ValueError):
        await device.write(40001, 220)
    assert not writes


@pytest.mark.usefixtures("sg_unit")
async def test_diagnostics_disabled(
    entity_ids: dict[str, str], entity_registry: er.EntityRegistry
) -> None:
    """Expose every SG diagnostic only on opt-in."""
    for key in DIAGNOSTICS:
        entry = entity_registry.async_get(entity_ids[key])
        assert entry.entity_category == EntityCategory.DIAGNOSTIC
        assert entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_sg_states(
    hass: HomeAssistant,
    sg_unit: MockModbusUnit,
    setup_entry: MockConfigEntry,
    entity_ids: dict[str, str],
    writes: list[WriteEvent],
) -> None:
    """Read effective limits and independent status flags without losing climate."""
    coordinator = setup_entry.runtime_data
    room = entity_ids["climate.room_1"]
    assert hass.states.get(room).state == "heat"
    for key, value, unit in (
        ("sg_power_limit", "12.5", "kW"),
        ("sg_percentage_limit", "65", "%"),
    ):
        state = hass.states.get(entity_ids[f"sensor.{key}"])
        assert state.state == value
        assert state.attributes["unit_of_measurement"] == unit
    for index, flags in enumerate((0, 1, 2, 4)):
        sg_unit.input.update({6: 17 | (flags << 13), 76: index})
        await coordinator.async_refresh()
        state = hass.states.get(entity_ids["sensor.sg_type"])
        assert state.attributes["device_class"] == "enum"
        assert state.attributes["options"] == TYPES
        assert state.state == TYPES[index]
        for bit, key in enumerate(FLAGS):
            assert hass.states.get(entity_ids[key]).state == (
                "on" if flags & (1 << bit) else "off"
            )

    sg_unit.input[6] = 0xFFFF
    await coordinator.async_refresh()
    assert hass.states.get(room).state == STATE_UNAVAILABLE
    with pytest.raises(ValueError):
        await coordinator.device.write(40001, 220)
    assert not writes


@pytest.fixture
def older_unit(
    evi_unit: MockModbusUnit, entry_data: dict[str, str | int]
) -> MockModbusUnit:
    """Serve the original EVI or the last map without SG Ready."""
    if entry_data["profile"] == "v2025":
        _modern_map(evi_unit, 76, 21)
    return evi_unit


@pytest.mark.parametrize("entry_data", ["auto", "v2025"], indirect=True)
@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_older_maps(
    hass: HomeAssistant,
    older_unit: MockModbusUnit,
    setup_entry: MockConfigEntry,
    entity_ids: dict[str, str],
    writes: list[WriteEvent],
) -> None:
    """High status and command bits remain reserved on EVI and 2025 maps."""
    assert set(DIAGNOSTICS).isdisjoint(entity_ids)
    coordinator = setup_entry.runtime_data
    room = entity_ids["climate.room_1"]
    assert hass.states.get(room).state == "heat"
    for bit in (13, 14, 15):
        older_unit.holding[5] = 2 | (1 << bit)
        with pytest.raises(ValueError):
            await coordinator.device.set_mode("auto")
        older_unit.holding[5] = 2
        older_unit.input[6] = 17 | (1 << bit)
        await coordinator.async_refresh()
        assert hass.states.get(room).state == STATE_UNAVAILABLE
        with pytest.raises(ValueError):
            await coordinator.device.write(40001, 220)
        older_unit.input[6] = 17
        await coordinator.async_refresh()
    assert not writes


@pytest.mark.parametrize("profile", ["auto", "v2026"])
async def test_corrupt_sg_after_setup(
    sg_unit: MockModbusUnit, profile: str, writes: list[WriteEvent]
) -> None:
    """Invalid feedback invalidates previous write permission until a good poll."""
    device = AcondDevice(sg_unit, profile)
    await device.read()
    sg_unit.holding[21] = 4
    with pytest.raises(AcondError, match="SG Ready"):
        await device.read()
    with pytest.raises(ValueError, match="unavailable"):
        await device.set_mode("auto")
    assert not writes
    sg_unit.holding[21] = 2
    assert (await device.read()).sg_ready
