"""Pump-wide operating mode and heating regulation controls."""

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AcondConfigEntry, AcondCoordinator
from .entity import AcondEntity
from .number import invalid_command, pump_status
from .protocol import Snapshot

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AcondSelectDescription(SelectEntityDescription):
    """Describe distinct feedback and command registers."""

    read_address: int
    write_address: int
    choices: dict[int, str]

    def supported(self, data: Snapshot) -> bool:
        """Check feedback and command register coverage."""
        return (
            data.profile in ("legacy", "extended")
            and self.read_address in data.inputs
            and self.write_address in data.holding
        )


_SELECTS = (
    AcondSelectDescription(
        key="mode",
        translation_key="mode",
        read_address=30014,
        write_address=40006,
        # 2 is reserved. Manual mode (5) has no documented command bit.
        choices={0: "auto", 1: "heat_pump", 3: "backup", 4: "off", 6: "cooling"},
    ),
    AcondSelectDescription(
        key="regulation",
        translation_key="regulation",
        read_address=30015,
        write_address=40007,
        choices={0: "acondtherm", 1: "equitherm", 2: "manual"},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcondConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up verified selectors only after explicit opt-in."""
    coordinator = entry.runtime_data
    if not coordinator.controls_enabled:
        return
    async_add_entities(
        AcondSelect(coordinator, description)
        for description in _SELECTS
        if description.supported(coordinator.data)
    )


class AcondSelect(AcondEntity, SelectEntity):
    """Report panel state and route commands to the matching protocol operation."""

    entity_description: AcondSelectDescription

    def __init__(
        self, coordinator: AcondCoordinator, description: AcondSelectDescription
    ) -> None:
        """Initialize a selector without writing to the controller."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._codes = {name: code for code, name in description.choices.items()}
        self._attr_options = list(self._codes)

    @property
    def available(self) -> bool:
        """Reject commands when controller feedback is absent or unrecognized."""
        return (
            super().available
            and self.coordinator.controls_enabled
            and pump_status(self.coordinator.data) is not None
            and self.entity_description.supported(self.coordinator.data)
            and self.current_option is not None
        )

    @property
    def current_option(self) -> str | None:
        """Return the option reported by the controller."""
        description = self.entity_description
        value = self.coordinator.data.inputs.get(description.read_address)
        return description.choices.get(value) if value is not None else None

    async def async_select_option(self, option: str) -> None:
        """Use the mode command handler for the shared bit field at 40006."""
        description = self.entity_description
        if not self.available or option not in self._codes:
            raise invalid_command()
        if description.write_address == 40006:
            await self.coordinator.async_set_mode(option)
            return
        await self.coordinator.async_write(
            description.write_address, self._codes[option]
        )
