#!/usr/bin/env bash
set -Eeuo pipefail

# Run the official Home Assistant Hassfest validator locally.
# HACS validation is intentionally skipped while the SDM repository is private.
# This script does not install or modify anything in Home Assistant.

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
INTEGRATION_DIR="$ROOT/custom_components/smart_device_manager"

if [[ ! -f "$INTEGRATION_DIR/manifest.json" ]]; then
  echo "ERROR: SDM integration not found: $INTEGRATION_DIR" >&2
  exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: Docker is not installed or not available in PATH." >&2
  exit 2
fi

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker daemon is not running or this user cannot access it." >&2
  exit 2
fi

cd "$ROOT"

echo
echo "============================================================"
echo "SDM validation - official Home Assistant Hassfest"
echo "============================================================"

docker pull ghcr.io/home-assistant/hassfest
docker run --rm \
  -v "$ROOT:/github/workspace" \
  -w /github/workspace \
  ghcr.io/home-assistant/hassfest

echo
echo "============================================================"
echo "VALIDATION SUMMARY"
echo "============================================================"
echo "PASS  Hassfest"
echo "SKIP  HACS (repository is private; validate when public)"
echo
echo "Home Assistant validation passed."
