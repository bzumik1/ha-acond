"""Read-only ACOND platforms, exercised through the HA state machine."""

import pytest
from homeassistant.const import STATE_UNKNOWN, UnitOfEnergy, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from modbus_connection.mock import MockModbusUnit
from pytest_homeassistant.common import MockConfigEntry


async def test_measured_evi_states(
    hass: HomeAssistant, entity_ids: dict[str, str], entity_registry: er.EntityRegistry
) -> None:
    """Expose the EVI's 18 input words without inventing extension data."""
    expected = {
        "sensor.indoor_temperature_1": "23.1",
        "sensor.indoor_target_1": "23.0",
        "sensor.dhw_temperature": "44.4",
        "sensor.return_temperature": "42.8",
        "sensor.outlet_temperature": "44.4",
        "sensor.outdoor_temperature": "6.6",
        "sensor.mode": "heat_pump",
        "sensor.regulation": "acondtherm",
        "binary_sensor.enabled": "on",
        "binary_sensor.circulation_1": "on",
        "binary_sensor.running": "off",
        "binary_sensor.fault": "off",
        "binary_sensor.dhw_heating": "off",
        "binary_sensor.defrosting": "off",
        "binary_sensor.backup_heating": "off",
        "binary_sensor.cooling": "off",
    }
    for key, value in expected.items():
        assert hass.states.get(entity_ids[key]).state == value, key
    temperature = hass.states.get(entity_ids["sensor.indoor_temperature_1"])
    assert temperature.attributes["unit_of_measurement"] == UnitOfTemperature.CELSIUS
    assert temperature.attributes["state_class"] == "measurement"
    target = hass.states.get(entity_ids["sensor.indoor_target_1"])
    assert "state_class" not in target.attributes
    for key in (
        "sensor.cooling_target",
        "sensor.electrical_power",
        "binary_sensor.fan",
    ):
        assert key not in entity_ids
    for key in (
        "sensor.indoor_temperature_2",
        "sensor.solar_temperature",
        "sensor.pool_temperature",
        "sensor.brine_temperature",
        "sensor.heartbeat",
        "binary_sensor.circulation_2",
        "binary_sensor.pool_circulation",
    ):
        entry = entity_registry.async_get(entity_ids[key])
        assert entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(entry.entity_id) is None


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_signed_temperatures_and_invalid_data(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    entity_ids: dict[str, str],
    evi_unit: MockModbusUnit,
) -> None:
    """Keep bad values local to their entities while exposing valid status bits."""
    assert hass.states.get(entity_ids["sensor.brine_temperature"]).state == "-0.1"
    assert hass.states.get(entity_ids["sensor.heartbeat"]).state == "140"
    evi_unit.input.update(
        {
            6: (1 << 12) | (1 << 8) | (1 << 2),
            9: 65536 - 501,  # just below the outdoor temperature minimum
            13: 2,  # reserved mode
            14: 3,  # unsupported regulation
            16: 256,  # beyond the heartbeat counter range
        }
    )
    await setup_entry.runtime_data.async_refresh()
    for key in ("outdoor_temperature", "mode", "regulation", "heartbeat"):
        assert hass.states.get(entity_ids[f"sensor.{key}"]).state == STATE_UNKNOWN
    for key in ("cooling", "defrosting", "fault"):
        assert hass.states.get(entity_ids[f"binary_sensor.{key}"]).state == "on"
    assert hass.states.get(entity_ids["binary_sensor.enabled"]).state == "off"


@pytest.fixture
def extended_unit(evi_unit: MockModbusUnit) -> None:
    """Simulate an extended controller with synthetic values from the documented map."""
    for offset in range(20, 76):
        evi_unit.fail_read(offset, None, register_type="input")
    evi_unit.input.update(
        {
            18: 180,
            19: 5000,
            24: 65,
            25: 2,  # invalid boolean
            26: 1520,
            27: 6080,
            28: 40,
            31: 1,
            32: 405,
            33: 1440,
            38: 496,
            39: 132,
            42: 65536 - 72,
            43: 6,
            44: 0b0101,
            45: 101,  # invalid percentage
        }
    )


@pytest.mark.usefixtures("extended_unit")
async def test_extended_states(
    hass: HomeAssistant, setup_entry: MockConfigEntry, entity_ids: dict[str, str]
) -> None:
    """Read energy statistics, schedules and the independent component word."""
    assert setup_entry.runtime_data.data.profile == "extended"
    expected = {
        "sensor.primary_pump_speed": "65",
        "sensor.electrical_power": "1520",
        "sensor.heating_power": "6080",
        "sensor.cop": "4.0",
        "sensor.silent_mode_start": "06:45",
        "sensor.silent_mode_stop": "24:00",
        "sensor.heating_energy_today": "49.6",
        "sensor.electrical_energy_today": "13.2",
        "sensor.evaporating_temperature": "-7.2",
        "sensor.rated_power": "20",
        "sensor.fan_speed": STATE_UNKNOWN,
        "binary_sensor.manual_pump_speed": STATE_UNKNOWN,
        "binary_sensor.silent_mode": "on",
        "binary_sensor.compressor": "on",
        "binary_sensor.fan": "off",
        "binary_sensor.primary_pump": "on",
        "binary_sensor.reversing_valve": "off",
    }
    for key, value in expected.items():
        assert hass.states.get(entity_ids[key]).state == value, key
    energy = hass.states.get(entity_ids["sensor.heating_energy_today"])
    assert energy.attributes["unit_of_measurement"] == UnitOfEnergy.KILO_WATT_HOUR
    assert energy.attributes["state_class"] == "total_increasing"


@pytest.fixture
def partial_extension(evi_unit: MockModbusUnit) -> None:
    """Expose the main and driver fault words with no SECMono or energy bank."""
    for offset in (20, 22, 23):
        evi_unit.fail_read(offset, None, register_type="input")
    evi_unit.input.update({20: 37, 22: 11})


@pytest.mark.usefixtures("partial_extension")
async def test_partial_extension(
    hass: HomeAssistant, entity_ids: dict[str, str]
) -> None:
    """A missing optional register must not hide valid adjacent diagnostics."""
    assert hass.states.get(entity_ids["sensor.fault_code"]).state == "37"
    assert hass.states.get(entity_ids["sensor.driver_fault_code"]).state == "11"
    assert "sensor.secmono_fault_code" not in entity_ids
    assert "sensor.electrical_power" not in entity_ids
