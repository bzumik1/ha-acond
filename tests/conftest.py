"""Home Assistant fixtures backed by an in-memory ACOND controller."""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from modbus_connection import IllegalDataAddressError
from modbus_connection.mock import MockModbusConnection, MockModbusUnit, WriteEvent
from pytest_homeassistant.common import MockConfigEntry


@pytest.fixture
def entry_data(request: pytest.FixtureRequest) -> dict[str, str | int]:
    """Return user input for a Modbus TCP controller."""
    return {
        "host": "acond.example",
        "port": 502,
        "device_id": 1,
        "profile": getattr(request, "param", "auto"),
    }


@pytest.fixture
def config_entry(
    request: pytest.FixtureRequest, entry_data: dict[str, str | int]
) -> MockConfigEntry:
    """Create an entry without adding it to Home Assistant."""
    return MockConfigEntry(
        domain="acond",
        title="ACOND",
        data=entry_data,
        options=getattr(request, "param", {}),
    )


@pytest.fixture
def mock_connection() -> MockModbusConnection:
    """Replay raw unsigned EVI words at zero-based Modbus offsets."""
    connection = MockModbusConnection()
    unit = connection.for_unit(1)
    # The last two input words and last eight holding words are zero padding.
    inputs = (230, 231, 200, 0, 450, 444, 17, 450, 428)
    inputs += (66, 0, 0, 300, 1, 0, 65535, 140, 444)
    holding = (230, 0, 200, 0, 450, 2, 0, 450, 0, 0, 0, 300)
    unit.input.update(enumerate(inputs + (0,) * 2))
    unit.holding.update(enumerate(holding + (0,) * 8))
    # The in-memory backend otherwise answers even unsupported probes with zeros.
    for offset in range(20, 125):
        unit.fail_read(offset, IllegalDataAddressError(2), register_type="input")
        unit.fail_read(offset, IllegalDataAddressError(2))
    return connection


@pytest.fixture
def evi_unit(mock_connection: MockModbusConnection) -> MockModbusUnit:
    """Access the same controller from the test and the integration."""
    return mock_connection.for_unit(1)


@pytest.fixture
def writes(evi_unit: MockModbusUnit) -> list[WriteEvent]:
    """Capture successful writes, including the wire function code."""
    events: list[WriteEvent] = []
    evi_unit.on_write(events.append)
    return events


@pytest.fixture
def mock_transport(mock_connection: MockModbusConnection) -> Iterator[MagicMock]:
    """Replace only the transport, keeping the real protocol and coordinator."""
    with patch(
        "homeassistant.components.modbus.connection.ModbusConnection",
        return_value=mock_connection,
    ) as constructor:
        yield constructor


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant, mock_transport: MagicMock, config_entry: MockConfigEntry
) -> MockConfigEntry:
    """Load an actual entry and wait for platform setup to finish."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    return config_entry


@pytest.fixture
def entity_ids(
    setup_entry: MockConfigEntry, entity_registry: er.EntityRegistry
) -> dict[str, str]:
    """Look up HA entity IDs by domain and translation key, independent of locale."""
    return {
        f"{entity.domain}.{entity.translation_key}": entity.entity_id
        for entity in er.async_entries_for_config_entry(
            entity_registry, setup_entry.entry_id
        )
    }
