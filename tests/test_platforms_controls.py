"""Opt-in ACOND commands issued through Home Assistant's entity services."""

from unittest.mock import call, patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from modbus_connection import IllegalDataAddressError, ModbusTimeoutError
from modbus_connection.mock import MockModbusUnit, WriteEvent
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


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
@pytest.mark.parametrize(
    ("key", "temperature", "offset", "word", "feedback"),
    [
        ("climate.room_1", 21.7, 0, 217, 217),
        ("climate.room_2", 19.2, 2, 192, 192),
        ("water_heater.dhw", 46, 4, 460, 459),
    ],
)
async def test_set_temperature(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
    key: str,
    temperature: float,
    offset: int,
    word: int,
    feedback: int,
) -> None:
    """Write a single setpoint, then read the effective target from the panel."""
    entity_id = entity_ids[key]
    # The panel can still apply a slightly different DHW target.
    evi_unit.on_write(lambda event: evi_unit.input.update({offset: feedback}))
    await hass.services.async_call(
        key.split(".")[0],
        "set_temperature",
        {"entity_id": entity_id, "temperature": temperature},
        blocking=True,
    )
    assert writes == [WriteEvent("holding", offset, [word], 6)]
    assert hass.states.get(entity_id).attributes["temperature"] == feedback / 10


@pytest.mark.parametrize("holding", [230, 210], ids=["ignored", "echoed"])
async def test_room_target_stale(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
    holding: int,
) -> None:
    """An echoed write cannot confirm a room target without matching feedback."""
    evi_unit.on_write(lambda event: evi_unit.holding.update({0: holding}))
    room_id = entity_ids["climate.room_1"]
    with (
        patch("custom_components.acond.climate.sleep") as sleep,
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": room_id, "temperature": 21},
            blocking=True,
        )
    assert err.value.translation_key == "room_target_unconfirmed"
    assert err.value.translation_placeholders == {"temperature": "21.0"}
    assert sleep.await_args_list == [call(0.5), call(1.5)]
    assert writes == [WriteEvent("holding", 0, [210], 6)]
    assert evi_unit.holding[0] == holding
    assert hass.states.get(room_id).attributes["temperature"] == 23


async def test_room_target_delayed(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
) -> None:
    """Stop re-reading as soon as the panel applies the room target."""
    room_id = entity_ids["climate.room_1"]
    with patch("custom_components.acond.climate.sleep") as sleep:
        sleep.side_effect = lambda delay: evi_unit.input.update({0: 210})
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": room_id, "temperature": 21},
            blocking=True,
        )
    sleep.assert_awaited_once_with(0.5)
    assert writes == [WriteEvent("holding", 0, [210], 6)]
    assert hass.states.get(room_id).attributes["temperature"] == 21


async def test_room_target_read_failure(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
) -> None:
    """A matching cached target cannot confirm a write after a failed refresh."""
    room_id = entity_ids["climate.room_1"]
    evi_unit.fail_read(0, ModbusTimeoutError(), register_type="input")
    with (
        patch("custom_components.acond.climate.sleep") as sleep,
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": room_id, "temperature": 23},
            blocking=True,
        )
    assert err.value.translation_key == "room_target_unconfirmed"
    sleep.assert_not_awaited()
    assert writes == [WriteEvent("holding", 0, [230], 6)]
    assert hass.states.get(room_id).state == STATE_UNAVAILABLE


async def test_mode_preserves_only_stable_flags(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
) -> None:
    """Re-read the mode word so a stale cache cannot overwrite other settings."""
    # After polling, the panel set solar, summer/winter and ACK.
    evi_unit.holding[5] = 0x100 | 0x40 | 0x20 | 2
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_ids["select.mode"], "option": "cooling"},
        blocking=True,
    )
    assert writes == [WriteEvent("holding", 5, [0x100 | 0x40 | 16], 6)]
    # The input register still reports heat pump mode.
    assert hass.states.get(entity_ids["select.mode"]).state == "heat_pump"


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
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
) -> None:
    """Enable the return target only when the panel confirms manual regulation."""
    number_id = entity_ids["number.manual_return_temperature"]
    assert hass.states.get(number_id).state == STATE_UNAVAILABLE
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_ids["select.regulation"], "option": "manual"},
        blocking=True,
    )
    assert hass.states.get(number_id).state == STATE_UNAVAILABLE
    evi_unit.input[14] = 2
    await setup_entry.runtime_data.async_refresh()
    assert float(hass.states.get(number_id).state) == 45
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": number_id, "value": 44.8},
        blocking=True,
    )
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
