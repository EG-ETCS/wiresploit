#!/usr/bin/env bash
# Kept so existing instructions still work: the advertiser is now
# advertise_core.py, which runs on Linux, macOS and Windows.
exec python3 "$(dirname "$0")/advertise_core.py" "$@"
