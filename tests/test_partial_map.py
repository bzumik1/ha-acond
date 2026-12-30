"""Test a limited controller with no manual return command."""

import pytest
from modbus_connection import IllegalDataAddressError
from modbus_connection.mock import MockModbusUnit


@pytest.fixture
def seven_holding(evi_unit: MockModbusUnit) -> None:
    """Supply a controller with mode and regulation but no address 40008."""
    evi_unit.fail_read(7, IllegalDataAddressError(2))


@pytest.mark.usefixtures("seven_holding")
@pytest.mark.parametrize("config_entry", [{"controls_enabled": True}], indirect=True)
async def test_partial_controls(entity_ids: dict[str, str]) -> None:
    """Offer the existing controls without a nonfunctional number entity."""
    assert "select.regulation" in entity_ids
    assert "number.manual_return_temperature" not in entity_ids
