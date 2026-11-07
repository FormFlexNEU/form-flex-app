#!/bin/bash
# Copy the app's recordings (CSV) from an iPhone plugged into this Mac.
# Usage: apps/patient/scripts/pull-recordings.sh [destination folder]   (default: ./phone-recordings)
# Needs Xcode. Works with the phone locked; it must be plugged in (or paired over Wi-Fi) and trusted.
set -euo pipefail

DEST="${1:-phone-recordings}"

# (devicectl prints its table on stderr when it isn't writing to a terminal)
DEVICE=$(xcrun devicectl list devices 2>&1 | awk '/physical/ && / available / { for (i = 1; i <= NF; i++) if ($i == "(UDID)") print $(i - 1) }' | head -1)
if [ -z "$DEVICE" ]; then
  echo "No iPhone found. Plug it in, unlock it, and tap Trust if it asks." >&2
  exit 1
fi

# The installed FormFlex app (its bundle ID can carry a suffix when signed with a personal team)
BUNDLE_ID="${FORMFLEX_BUNDLE_ID:-$(xcrun devicectl device info apps --device "$DEVICE" 2>&1 | awk '$2 ~ /^edu\.capstone\.formflex/ { print $2; exit }')}"
if [ -z "$BUNDLE_ID" ]; then
  echo "FormFlex isn't installed on that iPhone." >&2
  exit 1
fi

mkdir -p "$DEST"
xcrun devicectl device copy from --device "$DEVICE" --domain-type appDataContainer \
  --domain-identifier "$BUNDLE_ID" --source Documents/recordings --destination "$DEST" >/dev/null
echo "Copied to $DEST:"
ls -1 "$DEST"
