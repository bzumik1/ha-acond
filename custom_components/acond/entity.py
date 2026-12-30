"""Common ACOND entity behavior."""

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import AcondCoordinator


class AcondEntity(CoordinatorEntity[AcondCoordinator]):
    """An entity belonging to a single heat pump."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AcondCoordinator, key: str) -> None:
        """Keep entity identity stable when the Modbus endpoint changes."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"
        self._attr_device_info = coordinator.device_info
