"""Safety checks at the Acond control boundary, including direct method calls."""

from typing import Any

import pytest
from homeassistant.components.climate import HVACAction, HVACMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from modbus_connection import ModbusTimeoutError
from modbus_connection.mock import MockModbusUnit, WriteEvent
from pytest_homeassistant.common import MockConfigEntry

from custom_components.acond import climate, number, select, water_heater
from custom_components.acond.coordinator import AcondCoordinator
from custom_components.acond.protocol import AcondDevice, Snapshot

pytestmark = pytest.mark.parametrize(
    "config_entry", [{"controls_enabled": True}], indirect=True
)


@pytest.fixture
async def controls(
    hass: HomeAssistant, config_entry: MockConfigEntry, evi_unit: MockModbusUnit
) -> dict[str, Any]:
    """Collect entities before registration so HA cannot filter invalid calls."""
    device = AcondDevice(evi_unit)
    coordinator = AcondCoordinator(hass, config_entry, device)
    config_entry.runtime_data = coordinator
    coordinator.data = await device.read()
    entities: list[Any] = []
    for platform in (climate, number, select, water_heater):
        await platform.async_setup_entry(hass, config_entry, entities.extend)
    return {entity.translation_key: entity for entity in entities}


@pytest.mark.parametrize(
    "value", [None, "22", False, float("nan"), float("inf"), 9.99, 30.01]
)
async def test_invalid_temperature(
    controls: dict[str, Any], writes: list[WriteEvent], value: object
) -> None:
    """Reject invalid requests before rounding to the register resolution."""
    with pytest.raises(ServiceValidationError) as err:
        await controls["room_1"].async_set_temperature(temperature=value)
    assert err.value.translation_key == "invalid_command"
    assert not writes


@pytest.mark.parametrize(
    "failure",
    ["stale", "missing", "unknown", "invalid", "invalid_status", "missing_status"],
)
async def test_fail_closed(
    controls: dict[str, Any],
    config_entry: MockConfigEntry,
    writes: list[WriteEvent],
    failure: str,
) -> None:
    """A previously valid target cannot authorize a command after feedback is lost."""
    coordinator = config_entry.runtime_data
    snapshot = coordinator.data
    snapshot.inputs[30015] = 2
    assert all(entity.available for entity in controls.values())
    if failure == "stale":
        coordinator.last_update_success = False
    elif failure == "missing":
        coordinator.data = Snapshot(snapshot.inputs, {}, "legacy")
    elif failure == "unknown":
        coordinator.data = Snapshot(snapshot.inputs, snapshot.holding, "v13")
    elif failure == "invalid_status":
        snapshot.inputs[30007] = 0xFFFF
    elif failure == "missing_status":
        del snapshot.inputs[30007]
    else:
        snapshot.inputs.update(dict.fromkeys(snapshot.inputs, 65535))

    assert not any(entity.available for entity in controls.values())
    for method, value in (
        (controls["room_1"].async_set_temperature, {"temperature": 22}),
        (controls["dhw"].async_set_temperature, {"temperature": 45}),
        (controls["manual_return_temperature"].async_set_native_value, {"value": 40}),
        (controls["mode"].async_select_option, {"option": "auto"}),
        (controls["regulation"].async_select_option, {"option": "manual"}),
    ):
        with pytest.raises(ServiceValidationError):
            await method(**value)
    assert not writes


async def test_commands_without_feedback(
    setup_entry: MockConfigEntry, writes: list[WriteEvent]
) -> None:
    """Reject protocol-only settings and panel-only modes before writing."""
    coordinator = setup_entry.runtime_data
    with pytest.raises(ServiceValidationError) as err:
        await coordinator.async_write(40012, 300)
    assert err.value.translation_key == "invalid_command"
    with pytest.raises(ServiceValidationError) as err:
        await coordinator.async_set_mode("manual")
    assert err.value.translation_key == "invalid_command"
    assert not writes


async def test_no_implicit_mode_changes(
    controls: dict[str, Any], writes: list[WriteEvent]
) -> None:
    """Only explicit selector changes may operate on the whole pump."""
    room = controls["room_1"]
    await room.async_set_hvac_mode(HVACMode.HEAT)
    with pytest.raises(ServiceValidationError):
        await room.async_set_hvac_mode(HVACMode.OFF)
    with pytest.raises(ServiceValidationError):
        await room.async_set_temperature(temperature=20, hvac_mode=HVACMode.COOL)
    with pytest.raises(ServiceValidationError):
        await controls["dhw"].async_set_temperature(
            temperature=40, operation_mode="off"
        )
    with pytest.raises(ServiceValidationError):
        await controls["mode"].async_select_option("manual")
    with pytest.raises(ServiceValidationError):
        await controls["manual_return_temperature"].async_set_native_value(40)
    assert not writes


async def test_circuit_feedback(
    controls: dict[str, Any], config_entry: MockConfigEntry
) -> None:
    """Only the circuit with circulation should report auxiliary heating."""
    inputs = config_entry.runtime_data.data.inputs
    inputs[30007] = 1 | (1 << 5) | (1 << 9)
    assert controls["room_1"].hvac_action == HVACAction.IDLE
    assert controls["room_2"].hvac_action == HVACAction.HEATING
    inputs[30007] = 65535
    assert controls["room_1"].hvac_action is None
    assert controls["dhw"].current_operation is None


@pytest.mark.parametrize("read_fails", [False, True])
async def test_manual_regulation_rechecked(
    controls: dict[str, Any],
    config_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
    read_fails: bool,
) -> None:
    """Reject writes if the panel changed regulation or cannot confirm it."""
    config_entry.runtime_data.data.inputs[30015] = 2
    target = controls["manual_return_temperature"]
    assert target.available
    if read_fails:
        evi_unit.fail_requests(ModbusTimeoutError())
    else:
        evi_unit.input[14] = 1
    with pytest.raises(HomeAssistantError) as err:
        await target.async_set_native_value(40)
    assert err.value.translation_key == (
        "write_failed" if read_fails else "invalid_command"
    )
    assert not writes


@pytest.fixture
def fahrenheit(hass: HomeAssistant) -> None:
    """Load entities with Fahrenheit as the preferred display unit."""
    hass.config.units = US_CUSTOMARY_SYSTEM


@pytest.mark.usefixtures("fahrenheit")
async def test_display_units(
    hass: HomeAssistant,
    writes: list[WriteEvent],
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
) -> None:
    """Accept converted Fahrenheit setpoints, including the displayed DHW limit."""
    room = entity_ids["climate.room_1"]
    dhw = entity_ids["water_heater.dhw"]
    assert hass.states.get(room).attributes["temperature"] == 73.4
    assert hass.states.get(dhw).attributes["max_temp"] == 114.8
    evi_unit.on_write(
        lambda event: evi_unit.input.update({event.address: event.values[0]})
    )
    for domain, entity_id, value in (
        ("climate", room, 71),
        ("water_heater", dhw, 114.8),
    ):
        await hass.services.async_call(
            domain,
            "set_temperature",
            {"entity_id": entity_id, "temperature": value},
            blocking=True,
        )
    assert writes == [
        WriteEvent("holding", 0, [217], 6),
        WriteEvent("holding", 4, [460], 6),
    ]
    assert hass.states.get(room).attributes["temperature"] == 71.1
    assert hass.states.get(dhw).attributes["temperature"] == 114.8


async def test_missing_dhw_feedback(
    hass: HomeAssistant, controls: dict[str, Any], config_entry: MockConfigEntry
) -> None:
    """Do not offer a water heater when only the command buffer is present."""
    assert "dhw" in controls
    del config_entry.runtime_data.data.inputs[30005]
    entities: list[Any] = []
    await water_heater.async_setup_entry(hass, config_entry, entities.extend)
    assert not entities
