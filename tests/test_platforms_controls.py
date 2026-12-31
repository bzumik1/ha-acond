"""Opt-in ACOND commands issued through Home Assistant's entity services."""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from unittest.mock import AsyncMock, call, patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from modbus_connection import IllegalDataAddressError, ModbusTimeoutError
from modbus_connection.mock import MockModbusUnit, ReadEvent, WriteEvent
from pytest_homeassistant.common import MockConfigEntry

pytestmark = pytest.mark.parametrize(
    "config_entry", [{"controls_enabled": True}], indirect=True
)


async def test_controller_feedback(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
) -> None:
    """Distinguish pump activity, circulation, defrosting, cooling and DHW."""
    room_id = entity_ids["climate.room_1"]
    dhw_id = entity_ids["water_heater.dhw"]
    assert hass.states.get(entity_ids["climate.room_2"]) is None
    room = hass.states.get(room_id)
    assert room.attributes["current_temperature"] == 23.1
    assert room.attributes["temperature"] == 23
    assert room.attributes["hvac_modes"] == ["heat"]
    dhw = hass.states.get(dhw_id)
    assert dhw.attributes["current_temperature"] == 44.4
    assert dhw.attributes["temperature"] == 45
    assert hass.states.get(entity_ids["select.mode"]).state == "heat_pump"
    assert hass.states.get(entity_ids["select.regulation"]).state == "acondtherm"

    for status, mode, action, operation in (
        (17, "heat", "idle", "idle"),
        (19, "heat", "heating", "idle"),
        (19 | 8, "heat", "idle", "heating"),
        (19 | 256, "heat", "defrosting", "idle"),
        (19 | 4096, "cool", "cooling", "idle"),
        (0, "off", "off", "off"),
    ):
        evi_unit.input[6] = status
        await setup_entry.runtime_data.async_refresh()
        room = hass.states.get(room_id)
        assert room.state == mode
        assert room.attributes["hvac_action"] == action
        assert hass.states.get(dhw_id).state == operation

    evi_unit.input[6] = 0xFFFF
    evi_unit.input[13] = 5  # manual mode exists only as panel feedback
    await setup_entry.runtime_data.async_refresh()
    assert hass.states.get(room_id).state == STATE_UNAVAILABLE
    assert hass.states.get(dhw_id).state == STATE_UNAVAILABLE
    assert hass.states.get(entity_ids["select.mode"]).state == STATE_UNAVAILABLE
    assert hass.states.get(entity_ids["sensor.mode"]).state == "manual"
    assert hass.states.get(entity_ids["binary_sensor.fault"]).state == STATE_UNKNOWN
    assert not writes


@dataclass(frozen=True)
class Command:
    """One HA service request and the corresponding zero-based Modbus offsets."""

    key: str
    service: str
    data: dict[str, str | float]
    write: WriteEvent
    feedback: tuple[int, int]
    error: str

    async def send(self, hass: HomeAssistant, entity_id: str) -> None:
        """Issue the request through the registered platform."""
        await hass.services.async_call(
            self.key.split(".")[0],
            self.service,
            {"entity_id": entity_id, **self.data},
            blocking=True,
        )


@pytest.fixture(
    params=[
        Command(
            "climate.room_1",
            "set_temperature",
            {"temperature": 21.7},
            WriteEvent("holding", 0, [217], 6),
            (0, 217),
            "room_target_unconfirmed",
        ),
        Command(
            "climate.room_2",
            "set_temperature",
            {"temperature": 19.2},
            WriteEvent("holding", 2, [192], 6),
            (2, 192),
            "room_target_unconfirmed",
        ),
        Command(
            "water_heater.dhw",
            "set_temperature",
            {"temperature": 46},
            WriteEvent("holding", 4, [460], 6),
            (4, 460),
            "target_unconfirmed",
        ),
        Command(
            "number.manual_return_temperature",
            "set_value",
            {"value": 44.8},
            WriteEvent("holding", 7, [448], 6),
            (7, 448),
            "target_unconfirmed",
        ),
        Command(
            "select.mode",
            "select_option",
            {"option": "cooling"},
            WriteEvent("holding", 5, [16], 6),
            (13, 6),
            "option_unconfirmed",
        ),
        Command(
            "select.regulation",
            "select_option",
            {"option": "manual"},
            WriteEvent("holding", 6, [2], 6),
            (14, 2),
            "option_unconfirmed",
        ),
    ],
    ids=lambda command: command.key,
)
async def command(
    request: pytest.FixtureRequest,
    entity_registry_enabled_by_default: None,
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
) -> Command:
    """Start with both circuits enabled and a writable target under test."""
    command: Command = request.param
    if command.key == "number.manual_return_temperature":
        evi_unit.input[14] = evi_unit.holding[6] = 2
        await setup_entry.runtime_data.async_refresh()
    evi_unit.read_events.clear()
    return command


@pytest.fixture
def sleep() -> Iterator[AsyncMock]:
    """Skip only the coordinator's feedback delays."""
    with patch("custom_components.acond.coordinator.sleep") as mock_sleep:
        yield mock_sleep


@pytest.fixture
def documented_map(evi_unit: MockModbusUnit, entry_data: dict[str, str | int]) -> None:
    """Supply exactly the documented banks before the platforms are loaded."""
    profile = entry_data["profile"]
    if profile in ("auto", "legacy"):
        return
    inputs, holding = {
        "v234": (24, 14),
        "v41": (26, 16),
        "v2025": (76, 21),
        "v2026": (79, 24),
    }[profile]
    for offset in range(20, inputs):
        if offset != 21 or inputs < 76:
            evi_unit.fail_read(offset, None, register_type="input")
    for offset in range(20, holding):
        evi_unit.fail_read(offset, None)
    if profile == "v2026":
        evi_unit.input.update({6: 0xA011, 76: 1})


@pytest.mark.usefixtures("documented_map")
@pytest.mark.parametrize(
    ("entry_data", "delays"),
    [
        ("auto", ()),
        ("auto", (0.5,)),
        ("auto", (0.5, 1.5)),
        ("legacy", ()),
        ("v234", ()),
        ("v41", ()),
        ("v2025", ()),
        ("v2026", ()),
    ],
    indirect=["entry_data"],
)
async def test_confirmed_command(
    hass: HomeAssistant,
    command: Command,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
    sleep: AsyncMock,
    delays: tuple[float, ...],
) -> None:
    """Read immediately and stop retrying as soon as the panel applies the setting."""
    entity_id = entity_ids[command.key]
    offset, word = command.feedback

    def apply_after(delay: float) -> None:
        if delay == delays[-1]:
            evi_unit.input[offset] = word

    if delays:
        sleep.side_effect = apply_after
    else:
        evi_unit.on_write(lambda event: evi_unit.input.update({offset: word}))
    await command.send(hass, entity_id)
    assert sleep.await_args_list == [call(delay) for delay in delays]
    assert evi_unit.read_events.count(ReadEvent("input", 0, 18)) == len(delays) + 1
    assert writes == [command.write]
    state = hass.states.get(entity_id)
    if "temperature" in command.data:
        assert state.attributes["temperature"] == command.data["temperature"]
    elif "value" in command.data:
        assert float(state.state) == command.data["value"]
    else:
        assert state.state == command.data["option"]


@pytest.mark.parametrize("ignored", [True, False], ids=["ignored", "echoed"])
async def test_unconfirmed_command(
    hass: HomeAssistant,
    command: Command,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
    sleep: AsyncMock,
    ignored: bool,
) -> None:
    """Neither an ignored command nor a matching holding echo confirms a change."""
    entity_id = entity_ids[command.key]
    before = hass.states.get(entity_id)
    offset = command.write.address
    original = evi_unit.holding[offset]
    if ignored:
        evi_unit.on_write(lambda event: evi_unit.holding.update({offset: original}))
    with pytest.raises(HomeAssistantError) as err:
        await command.send(hass, entity_id)
    assert err.value.translation_key == command.error
    if command.error != "option_unconfirmed":
        assert err.value.translation_placeholders == {
            "temperature": str(command.feedback[1] / 10)
        }
    assert sleep.await_args_list == [call(0.5), call(1.5)]
    assert evi_unit.read_events.count(ReadEvent("input", 0, 18)) == 3
    assert writes == [command.write]
    assert evi_unit.holding[offset] == (
        original if ignored else command.write.values[0]
    )
    after = hass.states.get(entity_id)
    assert after.state == before.state
    assert after.attributes == before.attributes


async def test_confirmation_read_failure(
    hass: HomeAssistant,
    command: Command,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
    sleep: AsyncMock,
) -> None:
    """A matching cached target cannot confirm a write after a failed refresh."""
    entity_id = entity_ids[command.key]
    offset, word = command.feedback
    evi_unit.input[offset] = word
    await setup_entry.runtime_data.async_refresh()
    evi_unit.fail_read(0, ModbusTimeoutError(), register_type="input")
    with pytest.raises(HomeAssistantError) as err:
        await command.send(hass, entity_id)
    assert err.value.translation_key == command.error
    sleep.assert_not_awaited()
    assert writes == [command.write]
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE


async def test_unchanged_target_confirmed(
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
    sleep: AsyncMock,
) -> None:
    """A fresh poll can confirm the same value even if the whole snapshot is equal."""
    evi_unit.read_events.clear()
    await setup_entry.runtime_data.async_write(40001, 230)
    assert evi_unit.read_events.count(ReadEvent("input", 0, 18)) == 1
    sleep.assert_not_awaited()
    assert writes == [WriteEvent("holding", 0, [230], 6)]


async def test_skipped_confirmation_refresh(
    setup_entry: MockConfigEntry,
    writes: list[WriteEvent],
    sleep: AsyncMock,
) -> None:
    """A skipped refresh leaves a successful but stale snapshot in the coordinator."""
    coordinator = setup_entry.runtime_data
    assert coordinator.last_update_success
    assert coordinator.data.inputs[30001] == 230
    with (
        patch.object(coordinator, "async_refresh") as refresh,
        pytest.raises(HomeAssistantError) as err,
    ):
        await coordinator.async_write(40001, 230)
    assert err.value.translation_key == "room_target_unconfirmed"
    refresh.assert_awaited_once_with()
    sleep.assert_not_awaited()
    assert writes == [WriteEvent("holding", 0, [230], 6)]


async def test_confirmation_retry_failure(
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
    sleep: AsyncMock,
) -> None:
    """A failed retry must end confirmation without another delay or write."""

    def fail_retry(delay: float) -> None:
        evi_unit.fail_read(0, ModbusTimeoutError(), register_type="input")

    sleep.side_effect = fail_retry
    with pytest.raises(HomeAssistantError) as err:
        await setup_entry.runtime_data.async_set_mode("off")
    assert err.value.translation_key == "option_unconfirmed"
    sleep.assert_awaited_once_with(0.5)
    assert writes == [WriteEvent("holding", 5, [8], 6)]


async def test_commands_wait_for_confirmation(
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
    sleep: AsyncMock,
) -> None:
    """A mode change must wait through another platform's confirmation delay."""
    coordinator = setup_entry.runtime_data
    room_write = WriteEvent("holding", 0, [210], 6)

    async def confirm_room(delay: float) -> None:
        await asyncio.sleep(0)  # Give the concurrent mode command a turn.
        assert writes == [room_write]
        evi_unit.input[0] = 210

    def confirm_mode(event: WriteEvent) -> None:
        if event.address == 5:
            assert coordinator.data.inputs[30001] == 210
            evi_unit.input[13] = 4

    sleep.side_effect = confirm_room
    evi_unit.on_write(confirm_mode)
    await asyncio.gather(
        coordinator.async_write(40001, 210),
        coordinator.async_set_mode("off"),
    )
    sleep.assert_awaited_once_with(0.5)
    assert writes == [room_write, WriteEvent("holding", 5, [8], 6)]


async def test_dhw_adjusted_target(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
    sleep: AsyncMock,
) -> None:
    """Publish a panel-adjusted target but do not confirm even a one-tenth mismatch."""
    dhw = entity_ids["water_heater.dhw"]
    evi_unit.on_write(lambda event: evi_unit.input.update({4: 459}))
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "water_heater",
            "set_temperature",
            {"entity_id": dhw, "temperature": 46},
            blocking=True,
        )
    assert err.value.translation_key == "target_unconfirmed"
    assert sleep.await_args_list == [call(0.5), call(1.5)]
    assert writes == [WriteEvent("holding", 4, [460], 6)]
    assert hass.states.get(dhw).attributes["temperature"] == 45.9


@pytest.mark.parametrize(
    ("mode", "bit", "code"),
    [
        ("auto", 1, 0),
        ("heat_pump", 2, 1),
        ("backup", 4, 3),
        ("off", 8, 4),
        ("cooling", 16, 6),
    ],
)
async def test_mode_preserves_only_stable_flags(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
    mode: str,
    bit: int,
    code: int,
    sleep: AsyncMock,
) -> None:
    """Re-read the mode word so a stale cache cannot overwrite other settings."""
    # After polling, the panel set solar, summer/winter and ACK.
    evi_unit.holding[5] = 0x100 | 0x40 | 0x20 | 2
    evi_unit.on_write(lambda event: evi_unit.input.update({13: code}))
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_ids["select.mode"], "option": mode},
        blocking=True,
    )
    sleep.assert_not_awaited()
    assert writes == [WriteEvent("holding", 5, [0x100 | 0x40 | bit], 6)]
    assert hass.states.get(entity_ids["select.mode"]).state == mode


async def test_mode_rejects_reserved_bits(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
) -> None:
    """Do not overwrite an unsupported mode word that changed after polling."""
    evi_unit.holding[5] = 0x8000 | 2
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity_ids["select.mode"], "option": "auto"},
            blocking=True,
        )
    assert err.value.translation_key == "invalid_command"
    assert not writes


async def test_manual_return_requires_panel_confirmation(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
    sleep: AsyncMock,
) -> None:
    """Enable the return target only when the panel confirms manual regulation."""
    number_id = entity_ids["number.manual_return_temperature"]

    def confirm_manual(delay: float) -> None:
        assert hass.states.get(number_id).state == STATE_UNAVAILABLE
        evi_unit.input[14] = 2

    sleep.side_effect = confirm_manual
    assert hass.states.get(number_id).state == STATE_UNAVAILABLE
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_ids["select.regulation"], "option": "manual"},
        blocking=True,
    )
    sleep.assert_awaited_once_with(0.5)
    assert float(hass.states.get(number_id).state) == 45
    evi_unit.on_write(lambda event: evi_unit.input.update({7: 448}))
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": number_id, "value": 44.8},
        blocking=True,
    )
    assert float(hass.states.get(number_id).state) == 44.8
    # The panel returns to automatic regulation between polls. The last
    # published state is still writable, so the service must recheck it.
    evi_unit.input[14] = 0
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": number_id, "value": 44},
            blocking=True,
        )
    assert err.value.translation_key == "invalid_command"
    assert hass.states.get(number_id).state == STATE_UNAVAILABLE
    assert writes == [
        WriteEvent("holding", 6, [2], 6),
        WriteEvent("holding", 7, [448], 6),
    ]


@pytest.mark.parametrize(
    ("key", "data"),
    [
        ("water_heater.dhw", {"temperature": 46.1}),
        ("water_heater.dhw", {"temperature": 40, "operation_mode": "off"}),
        ("climate.room_1", {"temperature": 24, "hvac_mode": "cool"}),
        ("climate.room_1", {"temperature": 31}),
    ],
)
async def test_unsafe_temperature_commands(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    key: str,
    data: dict[str, str | float],
) -> None:
    """Reject out-of-range values and implicit mode changes without any write."""
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            key.split(".")[0],
            "set_temperature",
            {"entity_id": entity_ids[key], **data},
            blocking=True,
        )
    assert not writes


async def test_write_failure(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
) -> None:
    """Report transport failures to HA without changing the last confirmed state."""
    evi_unit.fail_write(0, ModbusTimeoutError())
    room_id = entity_ids["climate.room_1"]
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": room_id, "temperature": 21},
            blocking=True,
        )
    assert err.value.translation_key == "write_failed"
    assert hass.states.get(room_id).attributes["temperature"] == 23
    assert not writes


@pytest.fixture
def limited_holding(evi_unit: MockModbusUnit) -> None:
    """Make regulation the last available command register."""
    evi_unit.fail_read(7, IllegalDataAddressError(2))


@pytest.mark.usefixtures("limited_holding")
async def test_missing_return_command(
    entity_ids: dict[str, str],
) -> None:
    """Keep feedback and other controls when the return setpoint is read-only."""
    assert "sensor.return_target" in entity_ids
    assert "select.regulation" in entity_ids
    assert "number.manual_return_temperature" not in entity_ids
