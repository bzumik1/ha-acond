"""Constants for the ACOND heat pump integration."""

from enum import StrEnum

DOMAIN = "acond"
MANUFACTURER = "ACOND"

CONF_PROFILE = "profile"
CONF_CONTROLS_ENABLED = "controls_enabled"
CONF_COMPRESSOR_UNITS = "compressor_units"
COMPRESSOR_REGISTERS = frozenset({30020, 30024})

DEFAULT_PORT = 502
DEFAULT_DEVICE_ID = 1
CASCADE_DEVICE_ID = 2
DEFAULT_PROFILE = "auto"

# Effective values at 30014. Commands at 40006 use a separate bit field.
OPERATING_MODES = {
    0: "auto",
    1: "heat_pump",
    3: "backup",
    4: "off",
    5: "manual",
    6: "cooling",
}
# The panel reports manual mode but does not document a command bit for it.
SELECTABLE_MODES = {code: name for code, name in OPERATING_MODES.items() if code != 5}


class CompressorUnits(StrEnum):
    """User-selected interpretation of the model-dependent register pair."""

    RAW = "raw"
    CAPACITY = "capacity"
    RPM = "rpm"
