"""Diagnostics for an ACOND heat pump."""

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_PROFILE
from .coordinator import AcondConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AcondConfigEntry
) -> dict[str, Any]:
    """Report the latest snapshot without polling or exposing network addresses."""
    coordinator = entry.runtime_data
    snapshot = coordinator.data
    return {
        # Share just this section in compatibility reports. Omit readings,
        # network settings, user-defined identifiers and option values.
        "compatibility": {
            "configured_profile": entry.data[CONF_PROFILE],
            "layout": snapshot.profile,
            "sg_ready": snapshot.sg_ready,
            "input_keys": sorted(snapshot.inputs),
            "holding_keys": sorted(snapshot.holding),
        },
        "entry_data": async_redact_data(entry.data, {CONF_HOST}),
        "controls_enabled": coordinator.controls_enabled,
        "profile": snapshot.profile,
        "last_update_success": coordinator.last_update_success,
        "registers": {
            "inputs": snapshot.inputs,
            "holding": snapshot.holding,
        },
    }
