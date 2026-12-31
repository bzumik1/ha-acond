"""Regression cases for bounded controller maps and partial register banks."""

import pytest
from homeassistant.core import HomeAssistant
from modbus_connection import IllegalDataAddressError, ModbusTimeoutError
from modbus_connection.mock import MockModbusUnit, ReadEvent, WriteEvent
from pytest_homeassistant.common import MockConfigEntry

from custom_components.acond.protocol import AcondDevice, AcondError


def _extend(unit: MockModbusUnit, inputs: int, holding: int) -> None:
    """Remove EVI padding and allow exactly the requested register ranges."""
    for size, bank in ((inputs, "input"), (holding, "holding")):
        for i in range(76):
            unit.fail_read(
                i, None if i < size else IllegalDataAddressError(), register_type=bank
            )


@pytest.mark.parametrize(
    ("profile", "inputs", "holding"),
    [
        ("v234", 24, 14),
        ("v41", 26, 16),
        ("v2025", 76, 21),
    ],
)
async def test_fixed_map(
    profile: str,
    inputs: int,
    holding: int,
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
) -> None:
    """A fixed profile never tries addresses from a newer generation."""
    _extend(evi_unit, inputs, holding)
    expected = set(range(30001, 30001 + inputs))
    if profile == "v2025":
        evi_unit.fail_read(21, IllegalDataAddressError(), register_type="input")
        expected.remove(30022)
    device = AcondDevice(evi_unit, profile)
    first = await device.read()
    assert first.profile == "extended"
    assert first.inputs.keys() == expected
    assert first.holding.keys() == set(range(40001, 40001 + holding))
    initial = evi_unit.read_events.copy()
    assert sum(ev.count for ev in initial) == len(expected) + holding
    assert not writes
    assert await device.read() == first
    assert evi_unit.read_events == initial * 2


async def test_fixed_rejects_short_map(
    evi_unit: MockModbusUnit, writes: list[WriteEvent]
) -> None:
    """Never silently substitute a smaller layout when the user pinned one."""
    with pytest.raises(AcondError):
        await AcondDevice(evi_unit, "v234").write(40001, 220)
    assert not writes


@pytest.mark.parametrize("entry_data", ["inputs_only"], indirect=True)
@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_fc04_only(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
) -> None:
    """Even a stale opt-in cannot issue FC03 or a write in the input-only profile."""
    coordinator = setup_entry.runtime_data
    assert not coordinator.controls_enabled
    assert not coordinator.data.holding
    assert all(key.startswith(("sensor.", "binary_sensor.")) for key in entity_ids)
    assert hass.states.get(entity_ids["sensor.outlet_temperature"]).state == "44.4"
    await coordinator.async_refresh()
    with pytest.raises(ValueError, match="read-only"):
        await coordinator.device.set_mode("auto")
    assert evi_unit.read_events == [ReadEvent("input", 0, 18)] * 2
    assert not writes


async def test_inputs_only_rejects_empty(evi_unit: MockModbusUnit) -> None:
    """Padded v1.3 and zero-filled input banks are not contiguous layouts."""
    evi_unit.input.update({1: 0, 3: 0, 5: 0})
    with pytest.raises(AcondError, match="No matching"):
        await AcondDevice(evi_unit, "inputs_only").read()


async def test_short_holding_retains_extended_measurements(
    evi_unit: MockModbusUnit,
) -> None:
    """Truncated commands must not limit independent telemetry."""
    _extend(evi_unit, 49, 6)
    evi_unit.input.update({26: 2500, 27: 10000, 28: 40, 45: 81})
    device = AcondDevice(evi_unit)
    snapshot = await device.read()
    assert snapshot.inputs[30029] == 40
    assert snapshot.inputs[30046] == 81
    assert max(snapshot.holding) == 40006
    assert all(
        event.address == 0
        for event in evi_unit.read_events
        if event.register_type == "holding"
    )
    with pytest.raises(ValueError, match="unavailable"):
        await device.write(40001, 220)


@pytest.mark.parametrize("hole", [26, 27, 28, 30, 34, 40, 42, 48, 55, 68])
async def test_partial_energy(hole: int, evi_unit: MockModbusUnit) -> None:
    """Missing optional banks do not cost independent power or cooling data."""
    _extend(evi_unit, 76, 21)
    evi_unit.input.update({26: 1600, 27: 6080, 28: 38, 38: 102, 45: 88, 72: 63})
    evi_unit.fail_read(hole, IllegalDataAddressError(), register_type="input")
    device = AcondDevice(evi_unit)
    x = await device.read()
    for offset, word in ((26, 1600), (27, 6080), (28, 38)):
        if hole != offset:
            assert x.inputs[30001 + offset] == word
    assert x.inputs[30039] == 102 and x.inputs[30046] == 88
    assert x.inputs[30073] == 63
    assert 30001 + hole not in x.inputs
    assert 30022 not in x.inputs
    evi_unit.read_events.clear()
    assert await device.read() == x
    assert all(
        not ev.address <= hole < ev.address + ev.count
        for ev in evi_unit.read_events
        if ev.register_type == "input"
    )


async def test_partial_timeout(evi_unit: MockModbusUnit) -> None:
    """Do not cache a partial layout on a transient transport failure."""
    _extend(evi_unit, 76, 21)
    evi_unit.input[26] = 1500
    evi_unit.fail_read(34, IllegalDataAddressError(), register_type="input")
    evi_unit.fail_read(38, ModbusTimeoutError(), register_type="input")
    device = AcondDevice(evi_unit)
    with pytest.raises(AcondError) as err:
        await device.read()
    assert isinstance(err.value.__cause__, ModbusTimeoutError)
    evi_unit.fail_read(38, None, register_type="input")
    assert 30039 in (await device.read()).inputs


async def test_idle_modern_map(evi_unit: MockModbusUnit) -> None:
    """An all-zero modern bank gives no permission to read reserved 30022."""
    _extend(evi_unit, 76, 21)
    for value, profile in ((0, "legacy"), (5000, "extended")):
        evi_unit.input[19] = value
        data = await AcondDevice(evi_unit).read()
        assert data.profile == profile
        assert 30022 not in data.inputs and 30027 not in data.inputs
        assert all(
            not ev.address <= 21 < ev.address + ev.count
            for ev in evi_unit.read_events
            if ev.register_type == "input"
        )
