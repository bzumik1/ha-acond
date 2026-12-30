"""Verify Acond register discovery against in-memory Modbus units."""

import asyncio
from unittest.mock import patch

import pytest
from modbus_connection import (
    IllegalDataAddressError,
    IllegalDataValueError,
    ModbusConnectionError,
    ModbusProtocolError,
    ModbusTimeoutError,
    ServerDeviceBusyError,
)
from modbus_connection.mock import (
    MockModbusConnection,
    MockModbusUnit,
    ReadEvent,
    WriteEvent,
)

from custom_components.acond.protocol import AcondDevice, AcondError, Snapshot


def _unit(inputs: int, holding: int) -> MockModbusUnit:
    """Serve a bounded map. Reject requests crossing a register bank's end."""
    unit = MockModbusConnection().for_unit(1)
    unit.input.update({0: 210, 1: 212, 4: 450, 5: 440, 6: 17, 13: 1})
    unit.holding.update({0: 210, 4: 450, 5: 2})
    for index in range(inputs, 76):
        unit.fail_read(index, IllegalDataAddressError(), register_type="input")
    for index in range(holding, 21):
        unit.fail_read(index, IllegalDataAddressError())
    return unit


async def test_evi_capture(evi_unit: MockModbusUnit, writes: list[WriteEvent]) -> None:
    """Never expose the ten readable, undocumented padding words on the EVI."""
    device = AcondDevice(evi_unit)
    first = await device.read()
    assert first.profile == "legacy"
    assert first.inputs.keys() == set(range(30001, 30019))
    assert first.holding.keys() == set(range(40001, 40013))
    assert first.inputs[30016] == 65535
    assert first.inputs[30017] == 140
    assert first.holding[40006] == 2
    assert len(evi_unit.read_events) == 3

    evi_unit.input[16] = 150
    evi_unit.read_events.clear()
    second = await device.read()
    assert second.inputs[30017] == 150
    assert first.inputs[30017] == 140
    assert evi_unit.read_events == [
        ReadEvent("input", 0, 18),
        ReadEvent("holding", 0, 12),
    ]
    first.holding[40013] = 200
    with pytest.raises(ValueError, match="unavailable"):
        await device.write(40013, 200)
    assert not writes


@pytest.mark.parametrize(("inputs", "holding"), [(7, 6), (14, 8), (17, 12), (18, 12)])
async def test_short_maps(inputs: int, holding: int) -> None:
    """Discover each available prefix independently and cache its exact size."""
    unit = _unit(inputs, holding)
    device = AcondDevice(unit)
    first = await device.read()
    assert first.profile == "legacy"
    assert first.inputs.keys() == set(range(30001, 30001 + inputs))
    assert first.holding.keys() == set(range(40001, 40001 + holding))
    unit.read_events.clear()
    assert await device.read() == first
    assert unit.read_events == [
        ReadEvent("input", 0, inputs),
        ReadEvent("holding", 0, holding),
    ]


@pytest.mark.parametrize(("inputs", "holding"), [(6, 12), (18, 5)])
async def test_minimum_map_required(inputs: int, holding: int) -> None:
    """Require the status and command words."""
    with pytest.raises(AcondError) as err:
        await AcondDevice(_unit(inputs, holding)).read()
    assert isinstance(err.value.__cause__, IllegalDataAddressError)


async def test_legacy_disables_discovery() -> None:
    """Use exactly two exchanges even on the first read."""
    unit = _unit(76, 21)
    unit.input[19] = 5000
    data = await AcondDevice(unit, "legacy").read()
    assert data.profile == "legacy"
    assert unit.read_events == [ReadEvent("input", 0, 18), ReadEvent("holding", 0, 12)]


@pytest.mark.parametrize(("inputs", "holding"), [(24, 14), (26, 16), (76, 21)])
async def test_documented_extensions(inputs: int, holding: int) -> None:
    """Cover 2.34/2.35, xxx.41/AC781150 and the 2025 maps."""
    unit = _unit(inputs, holding)
    unit.input[19] = 5000
    expected = set(range(30001, 30001 + inputs))
    if inputs == 76:
        # Reserved on AC781180 and AC781207, even if a controller serves it.
        unit.input.update({21: 99, 34: 0x1234, 35: 0xFEDC, 74: 2, 75: 0})
        expected.remove(30022)
    else:
        unit.input[21] = 9
    device = AcondDevice(unit)
    first = await device.read()
    assert first.profile == "extended"
    assert first.inputs.keys() == expected
    assert first.holding.keys() == set(range(40001, 40001 + holding))
    if inputs == 76:
        assert (first.inputs[30035], first.inputs[30036]) == (0x1234, 0xFEDC)
        assert (first.inputs[30075], first.inputs[30076]) == (2, 0)
    else:
        assert first.inputs[30022] == 9
    unit.read_events.clear()
    assert await device.read() == first
    assert sum(event.count for event in unit.read_events) == len(expected) + holding


async def test_zero_padding_and_explicit_extension() -> None:
    """An idle optional bank alone carries no evidence of support in auto."""
    unit = _unit(26, 16)
    device = AcondDevice(unit)
    assert (await device.read()).profile == "legacy"
    assert (await AcondDevice(unit, "extended").read()).profile == "extended"


async def test_partial_optional_blocks() -> None:
    """Missing optional settings and later counters do not lose energy data."""
    unit = _unit(49, 12)
    unit.input[26] = 100
    unit.fail_read(21, IllegalDataAddressError(), register_type="input")
    data = await AcondDevice(unit).read()
    assert data.inputs[30027] == 100
    assert 30022 not in data.inputs
    assert max(data.inputs) == 30049
    assert max(data.holding) == 40012


async def test_missing_driver_block() -> None:
    """Do not infer a 2.34 map from only the first three extension words."""
    unit = _unit(21, 20)
    unit.input[19] = 4100
    assert (await AcondDevice(unit).read()).profile == "legacy"


async def test_rejected_count() -> None:
    """Allow controllers returning Modbus exception 3 on out-of-range probes."""
    unit = _unit(18, 12)
    unit.fail_read(18, IllegalDataValueError(), register_type="input")
    assert (await AcondDevice(unit).read()).profile == "legacy"


@pytest.mark.parametrize(
    "error",
    [ModbusTimeoutError(), ServerDeviceBusyError(), OSError(), ModbusProtocolError()],
)
async def test_probe_errors_retry(error: Exception) -> None:
    """Transient exceptions abort discovery and must not hide an extension."""
    unit = _unit(26, 16)
    unit.input[19] = 5000
    unit.fail_read(24, error, register_type="input")
    device = AcondDevice(unit)
    with pytest.raises(AcondError) as exc:
        await device.read()
    assert exc.value.__cause__ is error
    unit.fail_read(24, None, register_type="input")
    assert (await device.read()).inputs[30025] == 0


async def test_established_block_failure() -> None:
    """An established block must succeed on every poll."""
    unit = _unit(24, 14)
    unit.input[19] = 5000
    device = AcondDevice(unit)
    first = await device.read()
    unit.fail_read(20, IllegalDataAddressError(), register_type="input")
    with pytest.raises(AcondError):
        await device.read()
    unit.fail_read(20, None, register_type="input")
    assert await device.read() == first


@pytest.mark.parametrize(
    "response", [[], [0] * 19, [-1] * 18, [65536] * 18, [True] * 18]
)
async def test_malformed_words(response: list[int]) -> None:
    """Reject short, oversized and invalid words without a partial snapshot."""
    unit = _unit(18, 12)
    with (
        patch.object(unit, "read_input_registers", return_value=response),
        pytest.raises(AcondError, match="Invalid response"),
    ):
        await AcondDevice(unit).read()


async def test_v13() -> None:
    """Read only documented even wire offsets, normalizing to common addresses."""
    unit = _unit(13, 11)
    inputs = [230, 231, 210, 202, 450, 444, 3]
    holding = [230, 0, 210, 0, 450, 2]
    for index, value in enumerate(inputs):
        unit.input[2 * index] = value
    for index, value in enumerate(holding):
        unit.holding[2 * index] = value
    device = AcondDevice(unit, "v13")
    assert await device.read() == Snapshot(
        dict(enumerate(inputs, 30001)), dict(enumerate(holding, 40001)), "v13"
    )
    assert all(
        event.address % 2 == 0 and event.count == 1 for event in unit.read_events
    )
    with pytest.raises(ValueError, match="read-only"):
        await device.set_mode("auto")


async def test_invalid_profiles(evi_unit: MockModbusUnit) -> None:
    """Reject unknown and mismatched profiles."""
    with pytest.raises(ValueError):
        AcondDevice(evi_unit, "bad-profile")
    with pytest.raises(AcondError):
        await AcondDevice(evi_unit, "v13").read()


@pytest.mark.parametrize(
    ("mode", "bit"),
    [("auto", 1), ("heat_pump", 2), ("backup", 4), ("off", 8), ("cooling", 16)],
)
async def test_mode(
    evi_unit: MockModbusUnit, writes: list[WriteEvent], mode: str, bit: int
) -> None:
    """Read fresh flags and never replay fault acknowledgement."""
    device = AcondDevice(evi_unit)
    await device.read()
    evi_unit.holding[5] = 0x1C0 | 0x20 | 2
    evi_unit.read_events.clear()
    await device.set_mode(mode)
    assert evi_unit.read_events == [ReadEvent("holding", 5, 1)]
    assert writes == [WriteEvent("holding", 5, [0x1C0 | bit], 6)]


async def test_direct_mode_is_also_safe(
    evi_unit: MockModbusUnit, writes: list[WriteEvent]
) -> None:
    """Use the same mode path through both public methods."""
    evi_unit.holding[5] = 0x62
    await AcondDevice(evi_unit).write(40006, 8)
    assert writes == [WriteEvent("holding", 5, [0x48], 6)]


async def test_write_limits() -> None:
    """Send exactly one FC06 per user setting and validate both endpoints."""
    unit = _unit(76, 21)
    unit.input[26] = 100
    unit.input[14] = 2
    writes: list[WriteEvent] = []
    unit.on_write(writes.append)
    device = AcondDevice(unit)
    for address, low, high in [
        (40001, 100, 300),
        (40003, 100, 300),
        (40005, 100, 460),
        (40007, 0, 2),
        (40008, 100, 650),
        (40012, 100, 500),
        (40013, 150, 300),
        (40018, 0, 1),
        (40019, 0, 1440),
        (40020, 0, 1440),
    ]:
        for value in (low, high):
            await device.write(address, value)
            assert writes.pop() == WriteEvent("holding", address - 40001, [value], 6)
        for value in (low - 1, high + 1):
            with pytest.raises(ValueError):
                await device.write(address, value)
        assert not writes


async def test_unsafe_writes(
    evi_unit: MockModbusUnit, writes: list[WriteEvent]
) -> None:
    """No arbitrary writes, overrides, reset, invalid mode or implicit coercion."""
    device = AcondDevice(evi_unit)
    for address in (
        0,
        30001,
        40002,
        40004,
        40009,
        40010,
        40011,
        40014,
        40015,
        40016,
        40017,
        40021,
    ):
        with pytest.raises(ValueError):
            await device.write(address, 1)
    for value in (0, 3, 32, 33, 64, 65535, True):
        with pytest.raises(ValueError):
            await device.write(40006, value)
    with pytest.raises(ValueError):
        await device.set_mode("manual")
    assert not writes
    assert not evi_unit.read_events


async def test_write_errors(evi_unit: MockModbusUnit, writes: list[WriteEvent]) -> None:
    """Abort on a failed mode read and propagate failed writes without retries."""
    device = AcondDevice(evi_unit)
    await device.read()
    error = ModbusConnectionError()
    evi_unit.fail_read(5, error)
    with pytest.raises(AcondError) as exc:
        await device.set_mode("auto")
    assert exc.value.__cause__ is error
    evi_unit.fail_write(0, error)
    with pytest.raises(AcondError) as exc:
        await device.write(40001, 210)
    assert exc.value.__cause__ is error
    assert not writes


async def test_serialized_commands(evi_unit: MockModbusUnit) -> None:
    """Keep polls and other commands outside an in-flight read-modify-write."""
    device = AcondDevice(evi_unit)
    await device.read()
    evi_unit.read_events.clear()
    events: list[str] = []
    original = evi_unit.read_holding_registers

    async def read(address: int, count: int) -> list[int]:
        events.append("mode" if address == 5 else "poll")
        await asyncio.sleep(0)
        return await original(address, count)

    evi_unit.on_write(lambda event: events.append(f"write {event.address}"))
    with patch.object(evi_unit, "read_holding_registers", read):
        await asyncio.gather(
            device.set_mode("off"), device.read(), device.write(40001, 230)
        )
    assert events == ["mode", "write 5", "poll", "write 0"]


async def test_explicit_extension_requires_supported_addresses(
    evi_unit: MockModbusUnit,
) -> None:
    """An explicit profile must not overrule an illegal address."""
    with pytest.raises(AcondError, match="No extended"):
        await AcondDevice(evi_unit, "extended").read()


async def test_extended_padding() -> None:
    """A working compressor register alone does not establish a 2025 map."""
    unit = _unit(76, 21)
    unit.input[19] = 5000
    data = await AcondDevice(unit).read()
    assert data.inputs[30020] == 5000
    assert 30027 not in data.inputs
    assert 40018 not in data.holding


async def test_no_automatic_writes_to_unidentified_maps() -> None:
    """A padded v1.3 image and an empty PLC must not look like the EVI."""
    unit = MockModbusConnection().for_unit(1)
    device = AcondDevice(unit)
    with pytest.raises(AcondError, match="No matching"):
        await device.read()
    unit.input.update({0: 220, 2: 219, 4: 210, 6: 210, 8: 440, 10: 400, 12: 1})
    unit.holding.update({0: 220, 4: 210, 8: 440, 10: 2})
    with pytest.raises(AcondError, match="No matching"):
        await device.write(40003, 230)
    assert 2 not in unit.holding


@pytest.mark.parametrize(
    "word", [0, 0xFFFF, 3, 32, 0x40, 0x200 | 2, 0x8000 | 0x100 | 2]
)
async def test_invalid_fresh_mode(
    evi_unit: MockModbusUnit, writes: list[WriteEvent], word: int
) -> None:
    """Reject missing, conflicting or reserved feedback even after a good poll."""
    device = AcondDevice(evi_unit)
    await device.read()
    evi_unit.holding[5] = word
    with pytest.raises(ValueError, match="Invalid operating mode"):
        await device.set_mode("auto")
    assert not writes


@pytest.mark.parametrize(
    ("space", "offset", "word"),
    [
        ("input", 0, 0),
        ("input", 4, 65535),
        ("input", 6, 65535),
        ("input", 13, 2),
        ("input", 14, 3),
        ("holding", 5, 0),
        ("holding", 5, 3),
        ("holding", 5, 65535),
        ("holding", 6, 3),
    ],
)
async def test_ambiguous_feedback_revokes_write_access(
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
    space: str,
    offset: int,
    word: int,
) -> None:
    """Only a successful poll with plausible feedback permits another write."""
    device = AcondDevice(evi_unit)
    await device.read()
    bank = evi_unit.input if space == "input" else evi_unit.holding
    bank[offset] = word
    await device.read()
    with pytest.raises(ValueError):
        await device.write(40003, 235)
    assert not writes


async def test_invalid_feedback_temperatures(
    evi_unit: MockModbusUnit, writes: list[WriteEvent]
) -> None:
    """Zero-filled temperatures cannot identify the contiguous map."""
    evi_unit.input.update({1: 0, 5: 0})
    with pytest.raises(ValueError):
        await AcondDevice(evi_unit).write(40005, 420)
    assert not writes


async def test_short_map_cannot_authorize_writes() -> None:
    """The seven-word fallback cannot confirm operating mode or regulation."""
    unit = _unit(7, 6)
    with pytest.raises(ValueError):
        await AcondDevice(unit).write(40001, 230)
    assert unit.holding[0] == 210


async def test_failed_poll_revokes_authorization(
    evi_unit: MockModbusUnit, writes: list[WriteEvent]
) -> None:
    """A past successful poll is insufficient authorization after losing feedback."""
    device = AcondDevice(evi_unit)
    await device.read()
    evi_unit.fail_requests(ModbusTimeoutError())
    with pytest.raises(AcondError):
        await device.read()
    evi_unit.fail_requests(None)
    with pytest.raises(ValueError):
        await device.write(40001, 210)
    assert not writes
    await device.read()
    await device.write(40001, 210)
    assert len(writes) == 1


@pytest.mark.parametrize("regulation", [0, 1, 3, 65535])
async def test_manual_return_rereads_regulation(
    evi_unit: MockModbusUnit, writes: list[WriteEvent], regulation: int
) -> None:
    """The panel may have left manual regulation since the poll."""
    device = AcondDevice(evi_unit)
    evi_unit.input[14] = 2
    await device.read()
    evi_unit.input[14] = regulation
    evi_unit.read_events.clear()
    with pytest.raises(ValueError, match="Manual regulation"):
        await device.write(40008, 400)
    assert evi_unit.read_events == [ReadEvent("input", 14, 1)]
    assert not writes
    evi_unit.input[14] = 2
    await device.write(40008, 400)
    assert writes == [WriteEvent("holding", 7, [400], 6)]


async def test_missing_secmono() -> None:
    """Keep the other fault words when the controller rejects 30022."""
    unit = _unit(26, 16)
    unit.input[19] = 5000
    unit.fail_read(21, IllegalDataAddressError(), register_type="input")
    data = await AcondDevice(unit).read()
    assert 30022 not in data.inputs
    assert {30021, 30023} <= data.inputs.keys()
