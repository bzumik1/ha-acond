"""Return-water control and Modbus temperature setpoints for Acond."""

from dataclasses import dataclass

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import AcondConfigEntry, AcondCoordinator
from .entity import AcondEntity
from .protocol import Snapshot

PARALLEL_UPDATES = 1


def invalid_command() -> ServiceValidationError:
    """Return a translated error for an unsupported or unsafe request."""
    return ServiceValidationError(
        translation_domain=DOMAIN, translation_key="invalid_command"
    )


def pump_status(data: Snapshot) -> int | None:
    """Reject missing or invalid status without treating the off state as missing."""
    status = data.inputs.get(30007)
    # Bits 13–15 are reserved on both supported layouts.
    return status if status is not None and 0 <= status <= 0x1FFF else None


def temperature(raw: int | None, minimum: int, maximum: int) -> float | None:
    """Decode a nonnegative temperature in tenths, excluding invalid readings."""
    if raw is None or not minimum * 10 <= raw <= maximum * 10:
        return None
    return raw / 10


@dataclass(frozen=True, slots=True)
class Setpoint:
    """Verified input and command registers with Celsius limits."""

    read_address: int
    write_address: int
    minimum: int
    maximum: int

    def supported(self, data: Snapshot) -> bool:
        """Require both registers on a verified, contiguous register map."""
        return (
            data.profile in ("legacy", "extended")
            and self.read_address in data.inputs
            and self.write_address in data.holding
        )

    def read(self, data: Snapshot) -> float | None:
        """Read the controller's effective target, never the command buffer."""
        return temperature(
            data.inputs.get(self.read_address), self.minimum, self.maximum
        )

    def encode(self, value: object) -> int:
        """Check native Celsius bounds before rounding converted units to tenths."""
        if (
            not isinstance(value, (int, float))
            or not self.minimum <= value <= self.maximum
        ):
            raise invalid_command()
        return round(value * 10)


_RETURN = Setpoint(30008, 40008, 10, 65)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcondConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the manual return temperature when regulation is readable."""
    coordinator = entry.runtime_data
    if not coordinator.controls_enabled:
        return
    if _RETURN.supported(coordinator.data) and 30015 in coordinator.data.inputs:
        async_add_entities([AcondReturnTemperature(coordinator)])


class AcondReturnTemperature(AcondEntity, NumberEntity):
    """Desired return water temperature in standard (manual) regulation."""

    _attr_translation_key = "manual_return_temperature"
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = _RETURN.minimum
    _attr_native_max_value = _RETURN.maximum
    _attr_native_step = 0.1
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: AcondCoordinator) -> None:
        """Initialize the return water control."""
        super().__init__(coordinator, self._attr_translation_key)

    @property
    def available(self) -> bool:
        """Prevent setting a calculated target or implicitly switching regulation."""
        return (
            super().available
            and self.coordinator.controls_enabled
            and pump_status(self.coordinator.data) is not None
            and _RETURN.supported(self.coordinator.data)
            and self.coordinator.data.inputs.get(30015) == 2
            and self.native_value is not None
        )

    @property
    def native_value(self) -> float | None:
        """Return the active return water setpoint."""
        return _RETURN.read(self.coordinator.data)

    async def async_set_native_value(self, value: float) -> None:
        """Change only the return setpoint while in manual regulation."""
        if not self.available:
            raise invalid_command()
        raw = _RETURN.encode(value)
        try:
            await self.coordinator.async_write(_RETURN.write_address, raw)
        except ServiceValidationError:
            # The locked check of 30015 may have detected a panel change.
            # Refresh the displayed regulation before returning the rejection.
            await self.coordinator.async_refresh()
            raise
