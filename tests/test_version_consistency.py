"""Keep the Home Assistant manifest and SDM panel version in sync."""

import json
from pathlib import Path

from custom_components.smart_device_manager.const import VERSION


def test_manifest_version_matches_panel_version() -> None:
    manifest_path = (
        Path(__file__).parents[1]
        / "custom_components"
        / "smart_device_manager"
        / "manifest.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest["version"] == VERSION
