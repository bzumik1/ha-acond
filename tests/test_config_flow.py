"""Exercise ACOND setup, reconfiguration, and control opt-in through HA flows."""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.modbus.connection import async_get_connection_info
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from modbus_connection import ModbusError, ModbusTcpParams, ModbusTimeoutError
from modbus_connection.mock import MockModbusConnection, MockModbusUnit, WriteEvent
from pytest_homeassistant.common import MockConfigEntry

from custom_components.acond.const import DOMAIN
from custom_components.acond.protocol import PROFILES


@pytest.fixture(autouse=True)
def _prevent_setup(mock_transport: MagicMock) -> Iterator[None]:
    """Use real temporary units and avoid setting up platforms after a flow."""
    with patch("custom_components.acond.async_setup_entry", return_value=None):
        yield


async def _start(hass: HomeAssistant) -> str:
    """Open the connection form."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert not result["errors"]
    return result["flow_id"]


async def test_user_flow(
    hass: HomeAssistant,
    entry_data: dict[str, str | int],
    mock_transport: MagicMock,
    evi_unit: MockModbusUnit,
    writes: list[WriteEvent],
) -> None:
    """Read the default map once, then release the unit without writing."""
    result = await hass.config_entries.flow.async_configure(
        await _start(hass), {"host": " ACOND.Example. "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == entry_data
    assert result["result"].unique_id is None
    assert result["result"].options == {}
    mock_transport.assert_called_once_with(
        ModbusTcpParams(host="acond.example", port=502)
    )
    assert evi_unit.read_events
    assert not writes
    assert not async_get_connection_info(hass)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("host", "http://acond.example:502", "invalid_host"),
        ("host", "   ", "invalid_host"),
        ("port", 502.5, "invalid_integer"),
        ("device_id", 1.1, "invalid_integer"),
        ("device_id", 2, "reserved_unit"),
    ],
)
async def test_invalid_input(
    hass: HomeAssistant,
    entry_data: dict[str, str | int],
    mock_transport: MagicMock,
    field: str,
    value: str | float,
    error: str,
) -> None:
    """Reject malformed input before contacting a device."""
    result = await hass.config_entries.flow.async_configure(
        await _start(hass), {**entry_data, field: value}
    )
    assert result["errors"] == {field: error}
    mock_transport.assert_not_called()


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ModbusTimeoutError(), "cannot_connect"),
        (ModbusError(), "cannot_connect"),
        (HomeAssistantError(), "connection_conflict"),
    ],
)
async def test_failed_probe_then_retry(
    hass: HomeAssistant,
    mock_transport: MagicMock,
    entry_data: dict[str, str | int],
    error: Exception,
    reason: str,
) -> None:
    """A failed probe must release the temporary unit and allow a retry."""
    if isinstance(error, ModbusTimeoutError):
        failed = MockModbusConnection()
        failed.for_unit(1).fail_requests(error)
        mock_transport.side_effect = [failed, mock_transport.return_value]
    else:
        mock_transport.side_effect = [error, mock_transport.return_value]
    flow_id = await _start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, entry_data)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": reason}
    assert not async_get_connection_info(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, entry_data)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_wrong_profile(
    hass: HomeAssistant, entry_data: dict[str, str | int]
) -> None:
    """A contiguous EVI map is incompatible with the v1.3 status word."""
    result = await hass.config_entries.flow.async_configure(
        await _start(hass), {**entry_data, "profile": "v13"}
    )
    assert result["errors"] == {"base": "invalid_profile"}
    assert not async_get_connection_info(hass)


@pytest.mark.parametrize("reconfigure", [True, False])
async def test_duplicate_endpoint(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entry_data: dict[str, str | int],
    mock_transport: MagicMock,
    reconfigure: bool,
) -> None:
    """Neither a different profile nor reconfiguration can duplicate a unit."""
    config_entry.add_to_hass(hass)
    if reconfigure:
        other = MockConfigEntry(domain=DOMAIN, data={**entry_data, "device_id": 7})
        other.add_to_hass(hass)
        flow_id = (await other.start_reconfigure_flow(hass))["flow_id"]
    else:
        flow_id = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {**entry_data, "host": "ACOND.Example.", "profile": "legacy"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    mock_transport.assert_not_called()


async def test_other_unit(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entry_data: dict[str, str | int],
    mock_connection: MockModbusConnection,
) -> None:
    """Allow separate units behind the same gateway."""
    config_entry.add_to_hass(hass)
    unit = mock_connection.for_unit(7)
    unit.input.update(mock_connection.for_unit(1).input)
    unit.holding.update(mock_connection.for_unit(1).holding)
    data = {**entry_data, "device_id": 7}
    result = await hass.config_entries.flow.async_configure(await _start(hass), data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == data
    assert unit.read_events


@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
@pytest.mark.parametrize(
    ("changes", "enabled"),
    [
        ({"host": "2001:0db8::1"}, False),
        ({"port": 1502}, False),
        ({"device_id": 7}, False),
        ({"profile": "legacy"}, True),
    ],
)
async def test_reconfigure(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entry_data: dict[str, str | int],
    mock_connection: MockModbusConnection,
    changes: dict[str, str | int],
    enabled: bool,
) -> None:
    """Keep control permission only if the endpoint is unchanged."""
    config_entry.add_to_hass(hass)
    other = mock_connection.for_unit(7)
    other.input.update(mock_connection.for_unit(1).input)
    other.holding.update(mock_connection.for_unit(1).holding)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    data = {**entry_data, **changes}
    with patch.object(hass.config_entries, "async_reload") as reload_entry:
        result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
        await hass.async_block_till_done()
        reload_entry.assert_awaited_once_with(config_entry.entry_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    if "host" in changes:
        data["host"] = "2001:db8::1"
    assert config_entry.data == data
    assert config_entry.options == {"controls_enabled": enabled}


async def test_options(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """The options flow applies an explicit opt-in and requests one reload."""
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["data_schema"]({}) == {"controls_enabled": False}
    with patch.object(hass.config_entries, "async_reload") as reload_entry:
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"controls_enabled": True}
        )
        await hass.async_block_till_done()
        reload_entry.assert_awaited_once_with(config_entry.entry_id)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {"controls_enabled": True}


@pytest.mark.parametrize(
    "config_entry",
    [{"controls_enabled": True, "compressor_units": "rpm"}],
    indirect=True,
)
async def test_reconfigure_fc04(
    hass: HomeAssistant, config_entry: MockConfigEntry, evi_unit: MockModbusUnit
) -> None:
    """Validate all profile choices and clear stored control permissions on FC04."""
    config_entry.add_to_hass(hass)
    form = await config_entry.start_reconfigure_flow(hass)
    for profile in PROFILES:
        data = {**config_entry.data, "profile": profile}
        assert form["data_schema"](data) == data
    with patch.object(hass.config_entries, "async_reload"):
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"], {**config_entry.data, "profile": "inputs_only"}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["reason"] == "read_only_profile"
    assert config_entry.options == {"controls_enabled": False}
    assert [event.register_type for event in evi_unit.read_events] == ["input"]


@pytest.mark.parametrize("entry_data", ["inputs_only"], indirect=True)
async def test_profile_change_keeps_options_accessible(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """A cached property must not hide options after switching back to Legacy."""
    config_entry.add_to_hass(hass)
    assert config_entry.supports_options
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["reason"] == "read_only_profile"
    form = await config_entry.start_reconfigure_flow(hass)
    with patch.object(hass.config_entries, "async_reload"):
        await hass.config_entries.flow.async_configure(
            form["flow_id"], {**config_entry.data, "profile": "legacy"}
        )
        await hass.async_block_till_done()
    assert config_entry.supports_options
    options = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert options["data_schema"]({}) == {"controls_enabled": False}


@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_old_options_form(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """An option form opened for a previous pump cannot restore the old grant."""
    config_entry.add_to_hass(hass)
    options = await hass.config_entries.options.async_init(config_entry.entry_id)
    form = await config_entry.start_reconfigure_flow(hass)
    with patch.object(hass.config_entries, "async_reload"):
        await hass.config_entries.flow.async_configure(
            form["flow_id"], {**config_entry.data, "port": 1502}
        )
        await hass.async_block_till_done()
    assert config_entry.options == {"controls_enabled": False}
    result = await hass.config_entries.options.async_configure(
        options["flow_id"], {"controls_enabled": True}
    )
    assert result["reason"] == "entry_changed"
    assert config_entry.options == {"controls_enabled": False}
