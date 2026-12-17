#!/usr/bin/env bash
# Advertise the Dockerised Core on the lab network by mDNS, through the host's
# avahi-daemon (C-24).
#
# The Backend container sits on Docker's bridge network, so its own mDNS
# packets never leave the PC. avahi on the host can announce it instead: Core's
# API port is published on the host, so the PC's own address is the right one.
#
# Run from the repo root while the stack is up:
#     core/backend/tools/advertise_core.sh          # write the avahi service file
#     core/backend/tools/advertise_core.sh --remove # stop advertising
#
# It reads Core's core_id from the running Backend (the core-data volume, so it
# stays the same across rebuilds) and writes
# /etc/avahi/services/wiresploit-core.service, which avahi picks up by itself.
# Writing that file needs sudo, and the script asks before it does.
set -euo pipefail

SERVICE_FILE=/etc/avahi/services/wiresploit-core.service
API_PORT="${WIRESPLOIT_API_PORT:-8000}"
EVENTS_PORT="${WIRESPLOIT_INGEST_PORT:-9880}"
BACKEND_SERVICE=live-timeline-backend

if [[ "${1:-}" == "--remove" ]]; then
    if [[ -f "$SERVICE_FILE" ]]; then
        read -r -p "Remove $SERVICE_FILE and stop advertising Core? [y/N] " answer
        [[ "$answer" == [yY] ]] || { echo "Nothing changed."; exit 0; }
        sudo rm -- "$SERVICE_FILE"
        echo "Core is no longer advertised."
    else
        echo "Core is not advertised ($SERVICE_FILE does not exist)."
    fi
    exit 0
fi

command -v avahi-daemon >/dev/null || {
    echo "avahi-daemon is not installed: sudo apt install avahi-daemon avahi-utils" >&2
    exit 1
}
systemctl is-active --quiet avahi-daemon || {
    echo "avahi-daemon is not running: sudo systemctl enable --now avahi-daemon" >&2
    exit 1
}

core_id="$(docker compose exec -T "$BACKEND_SERVICE" cat /data/core_id 2>/dev/null | tr -d '[:space:]' || true)"
if [[ ! "$core_id" =~ ^[0-9a-f-]{36}$ ]]; then
    echo "Could not read Core's core_id from the $BACKEND_SERVICE container." >&2
    echo "Start the stack first (docker compose up -d) and run this from the repo root." >&2
    exit 1
fi

service_xml="<?xml version=\"1.0\" standalone='no'?>
<!DOCTYPE service-group SYSTEM \"avahi-service.dtd\">
<!-- Written by core/backend/tools/advertise_core.sh (run it with remove to delete). -->
<service-group>
  <name replace-wildcards=\"yes\">Wiresploit Core on %h</name>
  <service>
    <type>_wiresploit-core._tcp</type>
    <port>$API_PORT</port>
    <txt-record>core_id=$core_id</txt-record>
    <txt-record>api=v1</txt-record>
    <txt-record>events=$EVENTS_PORT</txt-record>
  </service>
</service-group>"

if [[ -f "$SERVICE_FILE" ]] && [[ "$(cat "$SERVICE_FILE")" == "$service_xml" ]]; then
    echo "Core is already advertised with core_id $core_id."
else
    echo "Writing $SERVICE_FILE (core_id $core_id, port $API_PORT). sudo asks for your password."
    printf '%s\n' "$service_xml" | sudo tee "$SERVICE_FILE" >/dev/null
fi

if command -v avahi-browse >/dev/null; then
    # avahi needs a few seconds to load the file and answer on every interface.
    for _ in 1 2 3 4 5; do
        sleep 2
        if timeout 8 avahi-browse -rtp _wiresploit-core._tcp 2>/dev/null | grep -q "core_id=$core_id"; then
            echo "Core is advertised by mDNS. Nodes without CORE_URL will find it."
            echo "A Node uses the address on its own network; docker and lo entries in"
            echo "avahi-browse are this PC's view of itself and are not sent to the lab."
            exit 0
        fi
    done
    echo "The file is written, but avahi-browse does not show Core yet." >&2
    echo "Check: journalctl -u avahi-daemon --since '5 min ago'" >&2
fi
