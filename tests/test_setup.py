"""Test ACOND setup failures, command validation, and diagnostics in Home Assistant."""

import json
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.diagnostics import REDACTED
from homeassistant.components.modbus.connection import async_get_connection_info
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from modbus_connection import (
    ModbusConnectionError,
    ModbusProtocolError,
    ModbusTimeoutError,
)
from modbus_connection.mock import MockModbusConnection, MockModbusUnit, WriteEvent
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ModbusConnectionError(), "unreachable"),
        (ModbusTimeoutError(), "unreachable"),
        (ModbusProtocolError(), "read_failed"),
    ],
)
async def test_first_refresh_failure(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_transport: MagicMock,
    evi_unit: MockModbusUnit,
    error: Exception,
    reason: str,
) -> None:
    """Retry transient first-read failures and release the held Modbus unit."""
    evi_unit.fail_requests(error)
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.error_reason_translation_key == reason
    assert not async_get_connection_info(hass)


async def test_connection_conflict(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Conflicting shared link settings require a configuration change."""
    config_entry.add_to_hass(hass)
    with patch(
        "custom_components.acond.async_get_unit", side_effect=HomeAssistantError
    ):
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    assert config_entry.error_reason_translation_key == "connection_conflict"


async def test_read_only_profile(
    hass: HomeAssistant,
    entry_data: dict[str, str | int],
    evi_unit: MockModbusUnit,
    mock_transport: MagicMock,
    writes: list[WriteEvent],
) -> None:
    """Even a stale opt-in cannot enable commands with the 2018 register map."""
    entry = MockConfigEntry(
        domain="acond",
        data={**entry_data, "profile": "v13"},
        options={"controls_enabled": True},
    )
    for index, value in enumerate([230, 231, 210, 202, 450, 444, 3]):
        evi_unit.input[2 * index] = value
    for index, value in enumerate([230, 0, 210, 0, 450, 2]):
        evi_unit.holding[2 * index] = value
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    options = await hass.config_entries.options.async_init(entry.entry_id)
    assert options["reason"] == "read_only_profile"
    assert not entry.runtime_data.controls_enabled
    with pytest.raises(ServiceValidationError) as err:
        await entry.runtime_data.async_set_mode("auto")
    assert err.value.translation_key == "controls_disabled"
    assert not writes


@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_invalid_write(
    setup_entry: MockConfigEntry, writes: list[WriteEvent]
) -> None:
    """Translate a rejected command without sending it to the unit."""
    with pytest.raises(ServiceValidationError) as err:
        await setup_entry.runtime_data.async_write(40001, 301)
    assert err.value.translation_key == "invalid_command"
    assert not writes


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup_entry: MockConfigEntry,
    evi_unit: MockModbusUnit,
) -> None:
    """Check that the diagnostics download uses cached data and hides the host."""
    evi_unit.read_events.clear()
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, setup_entry)
    assert not evi_unit.read_events
    assert setup_entry.data["host"] not in json.dumps(diagnostics)
    assert diagnostics["entry_data"] == {**setup_entry.data, "host": REDACTED}
    assert diagnostics["compatibility"] == {
        "configured_profile": "auto",
        "layout": "legacy",
        "sg_ready": False,
        "input_keys": list(range(30001, 30019)),
        "holding_keys": list(range(40001, 40013)),
    }
    assert diagnostics["profile"] == "legacy"
    assert diagnostics["last_update_success"]
    assert not diagnostics["controls_enabled"]
    assert diagnostics["registers"]["inputs"]["30001"] == 230
    assert diagnostics["registers"]["holding"]["40006"] == 2


async def test_reserved_cascade_unit(
    hass: HomeAssistant,
    entry_data: dict[str, str | int],
    mock_transport: MagicMock,
) -> None:
    """Reject the cascade ID even if a stored entry bypassed flow validation."""
    entry = MockConfigEntry(domain="acond", data={**entry_data, "device_id": 2})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.error_reason_translation_key == "reserved_unit"
    mock_transport.assert_not_called()


@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_opt_out_preserves_customizations(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_transport: MagicMock,
    evi_unit: MockModbusUnit,
    entity_registry: er.EntityRegistry,
    entity_ids: dict[str, str],
) -> None:
    """Retire default controls on opt-out and keep customized ones intact."""
    mode_id = entity_ids["select.mode"]
    room_id = entity_ids["climate.room_1"]
    disabled_id = entity_ids["select.regulation"]
    entity_registry.async_update_entity(room_id, name="Office")
    hot_water_id = "water_heater.custom_dhw"
    entity_registry.async_update_entity(
        entity_ids["water_heater.dhw"], new_entity_id=hot_water_id
    )
    entity_registry.async_update_entity(
        disabled_id, disabled_by=er.RegistryEntryDisabler.USER
    )
    other = MockConfigEntry(domain="acond", data={**setup_entry.data, "port": 1502})
    other.add_to_hass(hass)
    unrelated = entity_registry.async_get_or_create(
        "select",
        "acond",
        f"{other.entry_id}_mode",
        config_entry=other,
        translation_key="mode",
    )

    for enable in (False, True):
        # Reopening an unloaded entry creates a new connection to the same unit.
        connection = MockModbusConnection()
        connection.for_unit(1).input.update(evi_unit.input)
        connection.for_unit(1).holding.update(evi_unit.holding)
        mock_transport.return_value = connection
        result = await hass.config_entries.options.async_init(setup_entry.entry_id)
        await hass.config_entries.options.async_configure(
            result["flow_id"], {"controls_enabled": enable}
        )
        await hass.async_block_till_done()
        assert setup_entry.state is ConfigEntryState.LOADED
        assert setup_entry.runtime_data.controls_enabled is enable
        assert entity_registry.async_is_registered(mode_id) is enable
        assert entity_registry.async_get(room_id).name == "Office"
        assert entity_registry.async_is_registered(hot_water_id)
        assert (
            entity_registry.async_get(disabled_id).disabled_by
            is er.RegistryEntryDisabler.USER
        )
        assert entity_registry.async_is_registered(unrelated.entity_id)
        assert entity_registry.async_is_registered(
            entity_ids["sensor.outdoor_temperature"]
        )
