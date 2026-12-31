"""Test conversion of individual Acond input words independently of transport."""

import pytest
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import UnitOfEnergy

from custom_components.acond.binary_sensor import BINARY_SENSORS
from custom_components.acond.sensor import SENSORS

_BY_ADDRESS = {description.address: description for description in SENSORS}


@pytest.mark.parametrize(
    ("address", "word", "expected"),
    [
        (30009, 0xFF9C, -10.0),
        (30010, 0xFE0C, -50.0),
        (30010, 0xFE0B, None),
        (30011, 3000, 300.0),
        (30016, 0xFFFF, -0.1),  # Captured EVI word, not a global missing sentinel.
        (30018, 901, None),
        (30019, 0, None),
        (30019, 180, 18.0),
        (30021, 96, 96),  # Extended fault table goes beyond the old maximum.
        (30022, 42, 42),
        (30025, 100, 100),
        (30027, 0xFFFF, None),
        (30028, 20000, 20000),
        (30029, 42, 4.2),
        (30029, 1000, None),
        (30030, 0xFFF6, -1.0),
        (30033, 0, "00:00"),
        (30033, 390, "06:30"),
        (30034, 1440, "24:00"),
        (30034, 1441, None),
        (30041, 38, 3.8),
        (30042, 0xFC7C, -90.0),
        (30043, 0xFFF5, -1.1),
        (30044, 1, 12),
        (30044, 2, 5),
        (30044, 6, 20),
        (30044, 3, None),
        (30047, 101, None),
        (30048, 0xFFED, -1.9),
        (30049, 1024, 102.4),
    ],
)
def test_register_decoding(
    address: int, word: int, expected: float | str | None
) -> None:
    """Check scaling, signed conversion, range limits and clock endpoints."""
    assert _BY_ADDRESS[address].decode(word) == expected


@pytest.mark.parametrize(
    ("address", "values"),
    [
        (30014, ["auto", "heat_pump", None, "backup", "off", "manual", "cooling"]),
        (30015, ["acondtherm", "equitherm", "manual"]),
    ],
)
def test_controller_modes(address: int, values: list[str | None]) -> None:
    """Only documented enumerations are valid Home Assistant options."""
    sensor = _BY_ADDRESS[address]
    assert sensor.device_class == SensorDeviceClass.ENUM
    assert sensor.options == [value for value in values if value is not None]
    assert [sensor.decode(i) for i in range(len(values))] == values
    assert sensor.decode(len(values)) is None


@pytest.mark.parametrize("address", [30039, 30040, 30073, 30074])
def test_energy_counter(address: int) -> None:
    """Daily totals may reset to zero, but negative readings are invalid."""
    sensor = _BY_ADDRESS[address]
    assert sensor.device_class == SensorDeviceClass.ENERGY
    assert sensor.state_class == SensorStateClass.TOTAL_INCREASING
    assert sensor.native_unit_of_measurement == UnitOfEnergy.KILO_WATT_HOUR
    assert sensor.decode(53) == 5.3
    assert sensor.decode(0) == 0
    assert sensor.decode(0xFFFF) is None


@pytest.mark.parametrize("address", [30020, 30024])
def test_model_dependent_units(address: int) -> None:
    """Keep ambiguous PRO watts vs. non-PRO rpm out of physical statistics."""
    sensor = _BY_ADDRESS[address]
    assert not sensor.entity_registry_enabled_default
    assert sensor.native_unit_of_measurement is None
    assert sensor.state_class is None
    assert sensor.decode(5000) == 5000


@pytest.mark.parametrize(
    ("address", "keys"),
    [
        (
            30007,
            [
                "enabled",
                "running",
                "fault",
                "dhw_heating",
                "circulation_1",
                "circulation_2",
                "solar_circulation",
                "pool_circulation",
                "defrosting",
                "backup_heating",
                "summer_mode",
                "brine_circulation",
                "cooling",
                "sg1",
                "sg2",
                "sg_modbus_enabled",
            ],
        ),
        (30045, ["compressor", "fan", "primary_pump", "reversing_valve"]),
    ],
)
def test_independent_status_bits(address: int, keys: list[str]) -> None:
    """Check every component singly and ignore all reserved bits."""
    flags = [sensor for sensor in BINARY_SENSORS if sensor.address == address]
    for bit, expected in enumerate(keys):
        assert [flag.key for flag in flags if flag.decode(1 << bit)] == [expected]
    assert all(flag.decode(0xFFFF) is None for flag in flags)
    assert not any(flag.decode(0xFFFF << len(keys)) for flag in flags)


def test_boolean_registers() -> None:
    """Standalone flags are restricted to the documented values."""
    flags = {s.address: s for s in BINARY_SENSORS if s.bit is None}
    assert flags.keys() == {30026, 30031, 30032, 30068}
    for flag in flags.values():
        assert flag.decode(0) is False
        assert flag.decode(1) is True
        assert flag.decode(2) is None
        assert flag.decode(0xFFFF) is None
