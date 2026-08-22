#!/usr/bin/env bash
# Re-fetch the latest CircuitPython 10.x library bundle zip into ./lib/.
# This project currently has zero user-space libraries, but this script
# future-proofs the project when we add drivers (e.g. adafruit_bus_device
# for an I2C sensor, or a future DS18B20 onewire driver).
#
# Usage: ./scripts/bootstrap.sh

set -euo pipefail

cd "$(dirname "$0")/.."

RELEASES_URL="https://api.github.com/repos/adafruit/Adafruit_CircuitPython_Bundle/releases"

echo "Querying $RELEASES_URL for the latest CP 10.x mpy bundle..."

ZIP_URL=$(curl -sSL "$RELEASES_URL" | \
    grep -oE '"browser_download_url":[[:space:]]*"[^"]*adafruit-circuitpython-bundle-10\.x-mpy-[0-9]+\.zip"' | \
    head -n 1 | \
    sed -E 's/.*"([^"]+)".*/\1/')

if [ -z "$ZIP_URL" ]; then
    echo "ERROR: could not find a 10.x mpy bundle URL in the Adafruit releases." >&2
    echo "Check https://github.com/adafruit/Adafruit_CircuitPython_Bundle/releases" >&2
    exit 1
fi

TMP=$(mktemp -d)
trap "rm -rf $TMP" EXIT

echo "Downloading $ZIP_URL ..."
curl -sSL -o "$TMP/bundle.zip" "$ZIP_URL"

echo "Extracting into lib/ ..."
mkdir -p lib
unzip -q -o "$TMP/bundle.zip" -d "$TMP/unzipped"
cp -r "$TMP/unzipped/lib/." lib/

echo
echo "Done. lib/ now contains:"
ls lib/
echo
echo "Note: this copied EVERY library in the bundle. Trim lib/ to just the"
echo "ones you actually need (every .mpy costs CIRCUITPY space) and 'git add'"
echo "the ones you keep."
