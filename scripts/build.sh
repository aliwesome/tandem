#!/bin/bash
# Builds dist/Tandem.app from the sources.
set -euo pipefail
cd "$(dirname "$0")/.."
APP=dist/Tandem.app/Contents
rm -rf dist/Tandem.app
mkdir -p "$APP/MacOS" "$APP/Resources"
cp macos/Info.plist "$APP/"
cp macos/launcher.sh "$APP/MacOS/Tandem"
chmod +x "$APP/MacOS/Tandem"
cp macos/icon.icns requirements.txt LICENSE "$APP/Resources/"
cp -R tandem "$APP/Resources/"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +
echo "Built dist/Tandem.app"
