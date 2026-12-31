"""Protect the packaged integration against missing strings and icon keys."""

import json
from pathlib import Path

from custom_components.acond.binary_sensor import BINARY_SENSORS
from custom_components.acond.protocol import PROFILES
from custom_components.acond.sensor import SENSORS

_COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "acond"


def _keys(data: dict) -> set[tuple[str, ...]]:
    """Compare nested paths while allowing translated values."""
    return {
        (key, *path)
        for key, value in data.items()
        for path in (_keys(value) if isinstance(value, dict) else {()})
    }


def test_translation_coverage() -> None:
    """Every field, option and entity must exist in both languages."""
    source = json.loads((_COMPONENT / "strings.json").read_text())
    assert set(source["selector"]["profile"]["options"]) == set(PROFILES)
    for lang in ("en", "cs"):
        strings = json.loads((_COMPONENT / "translations" / f"{lang}.json").read_text())
        assert _keys(strings) == _keys(source)
        if lang == "en":
            assert strings == source
    for platform, descriptions in (
        ("sensor", SENSORS),
        ("binary_sensor", BINARY_SENSORS),
    ):
        keys = [description.key for description in descriptions]
        assert len(set(keys)) == len(keys)
        assert set(keys) == set(source["entity"][platform])
    icons = json.loads((_COMPONENT / "icons.json").read_text())
    for platform, entries in icons["entity"].items():
        assert set(entries) <= source["entity"][platform].keys()
