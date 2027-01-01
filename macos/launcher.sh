#!/bin/bash
# Starts Tandem. The first start prepares a private Python in
# ~/Library/Application Support/Tandem and needs the internet.
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
HOME_DIR="$HOME/Library/Application Support/Tandem"
LOG="$HOME/Library/Logs/Tandem.log"
mkdir -p "$HOME_DIR" "$(dirname "$LOG")"
exec >"$LOG" 2>&1
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
unset PYTHONHOME VIRTUAL_ENV
date; sw_vers; sysctl -n machdep.cpu.brand_string; uname -m
stop() { echo "FAILED: $1"; osascript -e 'on run a' -e 'display alert "Tandem can'"'"'t start" message (item 1 of a)' -e 'end run' "$1"; exit 1; }
[ "$(uname -m)" = arm64 ] || stop "It needs a Mac with Apple silicon (M1 or later)."
ENV="$HOME_DIR/python"
WANT="$(shasum "$RES/requirements.txt" | cut -d' ' -f1) $ENV"
if [ "$(cat "$ENV/ready" 2>/dev/null)" != "$WANT" ]; then
  osascript -e 'display notification "Preparing for the first start. The window opens in a minute or two." with title "Tandem"'
  UV="$(command -v uv)"
  if [ -z "$UV" ]; then
    xcode-select -p >/dev/null 2>&1 || stop "Install Xcode from the App Store first, open it once, then try again."
    T="$HOME_DIR/tools"
    [ -x "$T/bin/uv" ] || { python3 -m venv --clear "$T" && "$T/bin/python" -m pip install -q uv; } || stop "Couldn't download what it needs. Check the internet connection and open it again. Details: $LOG"
    UV="$T/bin/uv"
  fi
  echo "uv: $UV"
  "$UV" venv --clear --python 3.13 "$ENV" && VIRTUAL_ENV="$ENV" "$UV" pip install -r "$RES/requirements.txt" \
    || stop "Couldn't download what it needs. Check the internet connection and open it again. Details: $LOG"
  echo "$WANT" > "$ENV/ready"
fi
export PATH="$ENV/bin:$PATH" PYTHONPATH="$RES"
cd "$HOME_DIR"
"$ENV/bin/python" -m tandem "$@" || stop "It stopped unexpectedly. Details: $LOG"
