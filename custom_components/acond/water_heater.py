"""Domestic hot water temperature control for Acond."""

from typing import Any

from homeassistant.components.water_heater import (
    WaterHeaterEntity,
    WaterHeaterEntityFeature,
    WaterHeaterServiceArgument,
)
from homeassistant.const import PRECISION_TENTHS, STATE_OFF, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AcondConfigEntry, AcondCoordinator
from .entity import AcondEntity
from .number import Setpoint, invalid_command, pump_status, temperature

PARALLEL_UPDATES = 1

_DHW = Setpoint(30005, 40005, 10, 46)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcondConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose DHW only on a verified map with temperature and status feedback."""
    coordinator = entry.runtime_data
    if not coordinator.controls_enabled:
        return
    data = coordinator.data
    if _DHW.supported(data) and 30006 in data.inputs and 30007 in data.inputs:
        async_add_entities([AcondWaterHeater(coordinator)])


class AcondWaterHeater(AcondEntity, WaterHeaterEntity):
    """Acond DHW supports a setpoint and reports when heating is in progress."""

    _attr_translation_key = "dhw"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = _DHW.minimum
    _attr_max_temp = _DHW.maximum
    _attr_precision = PRECISION_TENTHS
    _attr_target_temperature_step = 0.1
    _attr_supported_features = WaterHeaterEntityFeature.TARGET_TEMPERATURE

    def __init__(self, coordinator: AcondCoordinator) -> None:
        """Initialize domestic hot water control."""
        super().__init__(coordinator, self._attr_translation_key)

    @property
    def available(self) -> bool:
        """Require valid controller feedback before accepting a new target."""
        return (
            super().available
            and self.coordinator.controls_enabled
            and _DHW.supported(self.coordinator.data)
            and self.native_target_temperature is not None
            and self.native_current_temperature is not None
            and self.current_operation is not None
        )

    @property
    def current_operation(self) -> str | None:
        """Report DHW activity separately from the controller's power state."""
        status = pump_status(self.coordinator.data)
        if status is None:
            return None
        if status & (1 << 3):
            return "heating"
        return "idle" if status & 1 else STATE_OFF

    @property
    def native_current_temperature(self) -> float | None:
        """Return measured tank temperature in Celsius."""
        return temperature(self.coordinator.data.inputs.get(30006), 0, 90)

    @property
    def native_target_temperature(self) -> float | None:
        """Return the effective DHW target in Celsius."""
        return _DHW.read(self.coordinator.data)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Change only the DHW setpoint, with no power or mode commands."""
        if not self.available or WaterHeaterServiceArgument.OPERATION_MODE in kwargs:
            raise invalid_command()
        raw = _DHW.encode(kwargs.get(WaterHeaterServiceArgument.TEMPERATURE))
        await self.coordinator.async_write(_DHW.write_address, raw)
