"""Measurements and controller readbacks from Acond input registers."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    REVOLUTIONS_PER_MINUTE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfRatio,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    COMPRESSOR_REGISTERS,
    CONF_COMPRESSOR_UNITS,
    OPERATING_MODES,
    CompressorUnits,
)
from .coordinator import AcondConfigEntry, AcondCoordinator
from .entity import AcondEntity

PARALLEL_UPDATES = 0

_REGULATIONS = {0: "acondtherm", 1: "equitherm", 2: "manual"}
_SG_TYPES = {0: "legacy", 1: "zero_power", 2: "power_limit", 3: "percentage_limit"}
# Register 30044 encodes a thermal capacity class.
_RATED_POWER_KW = {1: 12, 2: 5, 6: 20}


def _clock_time(minutes: int) -> str:
    """Preserve the controller's distinction between 00:00 and 24:00."""
    hours, minute = divmod(minutes, 60)
    return f"{hours:02}:{minute:02}"


@dataclass(frozen=True, kw_only=True)
class AcondSensorDescription(SensorEntityDescription):
    """Describe a single signed INT, with limits expressed in register units."""

    address: int
    minimum: int = 0
    maximum: int = 32767
    compressor_units: CompressorUnits | None = None
    convert: Callable[[int], int | float | str | None] = int

    def decode(self, word: int) -> int | float | str | None:
        """Convert the unsigned Modbus word before applying limits and scaling."""
        value = word - 65536 if word & 0x8000 else word
        if not self.minimum <= value <= self.maximum:
            return None
        return self.convert(value)


def _tenths(value: int) -> float:
    return value / 10


def _temperature(
    address: int,
    key: str,
    minimum: int,
    maximum: int,
    *,
    optional: bool = False,
    target: bool = False,
) -> AcondSensorDescription:
    """Describe a temperature, keeping setpoints out of measurement statistics."""
    return AcondSensorDescription(
        key=key,
        address=address,
        minimum=minimum,
        maximum=maximum,
        convert=_tenths,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        state_class=None if target else SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=not optional,
    )


def _percentage(address: int, key: str) -> AcondSensorDescription:
    return AcondSensorDescription(
        key=key,
        address=address,
        maximum=100,
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    )


def _daily_energy(address: int, key: str) -> AcondSensorDescription:
    """The daily counters accumulate tenths of a kWh and reset at midnight."""
    return AcondSensorDescription(
        key=key,
        address=address,
        convert=_tenths,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    )


def _power(address: int, key: str) -> AcondSensorDescription:
    return AcondSensorDescription(
        key=key,
        address=address,
        maximum=20000,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
    )


SENSORS = (
    _temperature(30001, "indoor_target_1", 100, 300, target=True),
    _temperature(30002, "indoor_temperature_1", 0, 500),
    _temperature(30003, "indoor_target_2", 100, 300, target=True, optional=True),
    _temperature(30004, "indoor_temperature_2", 0, 500, optional=True),
    _temperature(30005, "dhw_target", 100, 460, target=True),
    _temperature(30006, "dhw_temperature", 0, 900),
    # Manual control (40008) allows a wider range than automatic control.
    _temperature(30008, "return_target", 100, 650, target=True),
    _temperature(30009, "return_temperature", -100, 900),
    _temperature(30010, "outdoor_temperature", -500, 500),
    _temperature(30011, "solar_temperature", -500, 3000, optional=True),
    _temperature(30012, "pool_temperature", 0, 500, optional=True),
    _temperature(30013, "pool_target", 100, 500, target=True, optional=True),
    AcondSensorDescription(
        key="mode",
        address=30014,
        device_class=SensorDeviceClass.ENUM,
        options=list(OPERATING_MODES.values()),
        convert=OPERATING_MODES.get,
    ),
    AcondSensorDescription(
        key="regulation",
        address=30015,
        device_class=SensorDeviceClass.ENUM,
        options=list(_REGULATIONS.values()),
        convert=_REGULATIONS.get,
    ),
    _temperature(30016, "brine_temperature", -300, 500, optional=True),
    AcondSensorDescription(
        key="heartbeat",
        address=30017,
        maximum=255,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    _temperature(30018, "outlet_temperature", -100, 900),
    _temperature(30019, "cooling_target", 100, 300, target=True, optional=True),
    # Only the user can identify the units. Keep the two interpretations
    # separate from each other and from the original unitless diagnostics.
    AcondSensorDescription(
        key="heat_pump_capacity_limit",
        address=30020,
        compressor_units=CompressorUnits.CAPACITY,
        minimum=2000,
        maximum=20000,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    AcondSensorDescription(
        key="heat_pump_capacity",
        address=30024,
        compressor_units=CompressorUnits.CAPACITY,
        maximum=20000,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    AcondSensorDescription(
        key="compressor_speed_limit",
        address=30020,
        compressor_units=CompressorUnits.RPM,
        maximum=7000,
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
    ),
    AcondSensorDescription(
        key="compressor_speed",
        address=30024,
        compressor_units=CompressorUnits.RPM,
        maximum=7000,
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    AcondSensorDescription(
        key="compressor_limit_raw",
        address=30020,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    AcondSensorDescription(
        key="fault_code",
        address=30021,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # The protocol only reads this register on pre-2025 maps where it has
    # a defined meaning. Newer controllers reserve the address.
    AcondSensorDescription(
        key="secmono_fault_code",
        address=30022,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    AcondSensorDescription(
        key="driver_fault_code",
        address=30023,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    AcondSensorDescription(
        key="compressor_actual_raw",
        address=30024,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    _percentage(30025, "primary_pump_speed"),
    _power(30027, "electrical_power"),
    _power(30028, "heating_power"),
    AcondSensorDescription(
        key="cop",
        address=30029,
        maximum=999,
        convert=_tenths,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    _temperature(30030, "heater_outlet_temperature", -500, 1200, optional=True),
    AcondSensorDescription(
        key="silent_mode_start",
        address=30033,
        maximum=1440,
        convert=_clock_time,
    ),
    AcondSensorDescription(
        key="silent_mode_stop",
        address=30034,
        maximum=1440,
        convert=_clock_time,
    ),
    # No DINTs: the register order for multi-word totals is unconfirmed.
    _daily_energy(30039, "heating_energy_today"),
    _daily_energy(30040, "electrical_energy_today"),
    AcondSensorDescription(
        key="scop",
        address=30041,
        maximum=999,
        convert=_tenths,
        suggested_display_precision=1,
    ),
    _temperature(30042, "condensing_temperature", -900, 3000),
    _temperature(30043, "evaporating_temperature", -900, 3000),
    AcondSensorDescription(
        key="rated_power",
        address=30044,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        convert=_RATED_POWER_KW.get,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    _percentage(30046, "fan_speed"),
    _percentage(30047, "expansion_valve_position"),
    _temperature(30048, "suction_temperature", -32768, 32767),
    _temperature(30049, "discharge_temperature", -32768, 32767),
    _daily_energy(30073, "cooling_energy_today"),
    _daily_energy(30074, "cooling_electrical_energy_today"),
    AcondSensorDescription(
        key="sg_type",
        address=30077,
        device_class=SensorDeviceClass.ENUM,
        options=list(_SG_TYPES.values()),
        convert=_SG_TYPES.get,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    AcondSensorDescription(
        key="sg_power_limit",
        address=30078,
        maximum=1000,
        convert=_tenths,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    AcondSensorDescription(
        key="sg_percentage_limit",
        address=30079,
        maximum=100,
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcondConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors for the input registers supported by this controller."""
    coordinator = entry.runtime_data
    inputs = coordinator.data.inputs
    units = (
        entry.options.get(CONF_COMPRESSOR_UNITS)
        if COMPRESSOR_REGISTERS.issubset(inputs)
        else None
    )
    async_add_entities(
        AcondSensor(coordinator, description)
        for description in SENSORS
        if description.address in inputs
        and (
            description.compressor_units is None
            or description.compressor_units == units
        )
    )


class AcondSensor(AcondEntity, SensorEntity):
    """An Acond input register exposed as a sensor."""

    entity_description: AcondSensorDescription

    def __init__(
        self, coordinator: AcondCoordinator, description: AcondSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_translation_key = description.key

    @property
    def available(self) -> bool:
        """Require a successful refresh containing this register."""
        return (
            super().available
            and self.entity_description.address in self.coordinator.data.inputs
        )

    @property
    def native_value(self) -> int | float | str | None:
        """Return the decoded reading, or unknown for unrecognized values."""
        description = self.entity_description
        word = self.coordinator.data.inputs.get(description.address)
        return None if word is None else description.decode(word)
