"""Room temperature control for Acond heating circuits."""

from asyncio import sleep
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    ClimateServiceArgument,
    HVACAction,
    HVACMode,
)
from homeassistant.const import PRECISION_TENTHS, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import AcondConfigEntry, AcondCoordinator
from .entity import AcondEntity
from .number import Setpoint, invalid_command, pump_status, temperature

PARALLEL_UPDATES = 1

_ROOMS = (Setpoint(30001, 40001, 10, 30), Setpoint(30003, 40003, 10, 30))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcondConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose room targets only on controllers reporting circuit feedback."""
    coordinator = entry.runtime_data
    if not coordinator.controls_enabled:
        return
    data = coordinator.data
    async_add_entities(
        AcondRoom(coordinator, circuit, target)
        for circuit, target in enumerate(_ROOMS, start=1)
        if target.supported(data) and target.read_address + 1 in data.inputs
    )


class AcondRoom(AcondEntity, ClimateEntity):
    """A circuit has an independent setpoint, but no independent mode command."""

    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_precision = PRECISION_TENTHS
    _attr_target_temperature_step = 0.1
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE

    def __init__(
        self, coordinator: AcondCoordinator, circuit: int, target: Setpoint
    ) -> None:
        """Initialize a circuit, leaving the optional second one disabled."""
        key = f"room_{circuit}"
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._attr_entity_registry_enabled_default = circuit == 1
        self._target = target
        self._attr_min_temp = target.minimum
        self._attr_max_temp = target.maximum
        self._circulation_mask = 1 << (3 + circuit)

    @property
    def available(self) -> bool:
        """Require current, valid controller feedback before accepting changes."""
        return (
            super().available
            and self.coordinator.controls_enabled
            and self._target.supported(self.coordinator.data)
            and self.native_target_temperature is not None
            and self.native_current_temperature is not None
            and self.hvac_mode is not None
        )

    @property
    def native_current_temperature(self) -> float | None:
        """Return the measured room temperature from the adjacent input."""
        return temperature(
            self.coordinator.data.inputs.get(self._target.read_address + 1), 0, 50
        )

    @property
    def native_target_temperature(self) -> float | None:
        """Return the effective room target in Celsius."""
        return self._target.read(self.coordinator.data)

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Reflect panel mode. Automatic source selection is still heating."""
        data = self.coordinator.data
        status = pump_status(data)
        mode = data.inputs.get(30014)
        if status is None or mode not in (0, 1, 3, 4, 5, 6):
            return None
        if mode == 4 or not status & 1:
            return HVACMode.OFF
        if mode == 6 or status & (1 << 12):
            return HVACMode.COOL
        return HVACMode.HEAT

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Only the global mode selector can change modes for all circuits."""
        return [mode] if (mode := self.hvac_mode) is not None else []

    @property
    def hvac_action(self) -> HVACAction | None:
        """Distinguish circuit activity from DHW heating and pump circulation."""
        mode = self.hvac_mode
        if mode is None:
            return None
        if mode == HVACMode.OFF:
            return HVACAction.OFF
        status = self.coordinator.data.inputs[30007]
        if status & (1 << 8):
            return HVACAction.DEFROSTING
        if not status & self._circulation_mask or status & (1 << 3):
            return HVACAction.IDLE
        if status & (1 << 12):
            return HVACAction.COOLING
        if mode == HVACMode.HEAT and status & ((1 << 1) | (1 << 9)):
            return HVACAction.HEATING
        return HVACAction.IDLE

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Accept only the existing mode without modifying the entire pump."""
        if not self.available or hvac_mode != self.hvac_mode:
            raise invalid_command()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set a room target without implicitly changing pump mode."""
        mode = self.hvac_mode
        if (
            not self.available
            or kwargs.get(ClimateServiceArgument.HVAC_MODE, mode) != mode
        ):
            raise invalid_command()
        raw = self._target.encode(kwargs.get(ClimateServiceArgument.TEMPERATURE))
        await self.coordinator.async_write(self._target.write_address, raw)

        # async_write already refreshed the panel. Only retry reads on a mismatch.
        for delay in (0, 0.5, 1.5):
            if delay:
                await sleep(delay)
                await self.coordinator.async_refresh()
            if not self.coordinator.last_update_success:
                break
            if self.coordinator.data.inputs.get(self._target.read_address) == raw:
                return

        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="room_target_unconfirmed",
            translation_placeholders={"temperature": str(raw / 10)},
        )
