"""Acond heat pump status flags and component activity."""

from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AcondConfigEntry, AcondCoordinator
from .entity import AcondEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class AcondBinarySensorDescription(BinarySensorEntityDescription):
    """Describe a bit in a status word or a standalone boolean register."""

    address: int
    bit: int | None = None
    requires_sg: bool = False

    def decode(self, word: int) -> bool | None:
        """Return unknown for invalid boolean values, never mask them to bit 0."""
        if self.bit is None:
            return bool(word) if word in (0, 1) else None
        if word == 0xFFFF:
            return None
        return bool(word & (1 << self.bit))


def _status(
    bit: int,
    key: str,
    *,
    optional: bool = False,
    device_class: BinarySensorDeviceClass | None = BinarySensorDeviceClass.RUNNING,
) -> AcondBinarySensorDescription:
    """Describe one flag of the controller's heat pump status word."""
    return AcondBinarySensorDescription(
        key=key,
        address=30007,
        bit=bit,
        requires_sg=bit >= 13,
        entity_category=EntityCategory.DIAGNOSTIC if bit >= 13 else None,
        device_class=device_class,
        entity_registry_enabled_default=not optional,
    )


_V13_FLAGS = (
    _status(0, "enabled", device_class=None),
    _status(1, "running"),
    _status(2, "fault", device_class=BinarySensorDeviceClass.PROBLEM),
)
BINARY_SENSORS = (
    *_V13_FLAGS,
    _status(3, "dhw_heating"),
    _status(4, "circulation_1"),
    _status(5, "circulation_2", optional=True),
    _status(6, "solar_circulation", optional=True),
    _status(7, "pool_circulation", optional=True),
    _status(8, "defrosting"),
    _status(9, "backup_heating"),
    _status(10, "summer_mode", device_class=None),
    _status(11, "brine_circulation", optional=True),
    _status(12, "cooling"),
    _status(13, "sg1", optional=True, device_class=None),
    _status(14, "sg2", optional=True, device_class=None),
    _status(15, "sg_modbus_enabled", optional=True, device_class=None),
    AcondBinarySensorDescription(
        key="manual_pump_speed",
        address=30026,
    ),
    AcondBinarySensorDescription(
        key="manual_heater",
        address=30031,
        entity_registry_enabled_default=False,
    ),
    AcondBinarySensorDescription(
        key="silent_mode",
        address=30032,
    ),
    AcondBinarySensorDescription(
        key="compressor",
        address=30045,
        bit=0,
        device_class=BinarySensorDeviceClass.RUNNING,
    ),
    AcondBinarySensorDescription(
        key="fan",
        address=30045,
        bit=1,
        device_class=BinarySensorDeviceClass.RUNNING,
    ),
    AcondBinarySensorDescription(
        key="primary_pump",
        address=30045,
        bit=2,
        device_class=BinarySensorDeviceClass.RUNNING,
    ),
    AcondBinarySensorDescription(
        key="reversing_valve",
        address=30045,
        bit=3,
    ),
    AcondBinarySensorDescription(
        key="plc_reset",
        address=30068,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcondConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up status flags from the detected input register map."""
    coordinator = entry.runtime_data
    descriptions = _V13_FLAGS if coordinator.data.profile == "v13" else BINARY_SENSORS
    async_add_entities(
        AcondBinarySensor(coordinator, description)
        for description in descriptions
        if description.address in coordinator.data.inputs
        and (not description.requires_sg or coordinator.data.sg_ready)
    )


class AcondBinarySensor(AcondEntity, BinarySensorEntity):
    """A read-only heat pump status flag."""

    entity_description: AcondBinarySensorDescription

    def __init__(
        self, coordinator: AcondCoordinator, description: AcondBinarySensorDescription
    ) -> None:
        """Initialize the binary sensor."""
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
    def is_on(self) -> bool | None:
        """Read the flag from the current input snapshot."""
        description = self.entity_description
        word = self.coordinator.data.inputs.get(description.address)
        return None if word is None else description.decode(word)
