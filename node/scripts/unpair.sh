#!/usr/bin/env bash
# Make the Node forget the Core it is paired with, so it can be paired again.
#
# Run it on the Pi, from the Node install folder:
#   <install_dir>/scripts/unpair.sh
# It deletes the pairing record (PAIRING_FILE, default <install_dir>/pairing.json)
# after asking, then offers to restart the agent's systemd unit when there is
# one. node.conf and the pairing code on the sticker are left as they are.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
# SC1091: plain `shellcheck` does not follow it; `shellcheck -x` does.
# shellcheck source=lib/config.sh disable=SC1091
source "$SCRIPT_DIR/lib/config.sh"

AGENT_UNIT="${NODE_AGENT_UNIT:-wiresploit-node-agent.service}"

show_usage() {
    cat <<'EOF'
Usage: <install_dir>/scripts/unpair.sh [--yes]

Deletes the pairing record (PAIRING_FILE in node.conf, default
<install_dir>/pairing.json) after asking. If the agent runs as a systemd unit,
it then shows the restart command and asks before running sudo. The Node is
unpaired for Core only after the agent restarts; Core still lists it until you
forget it there.

Options:
  --yes       do not ask before deleting (the restart is still asked)
  -h, --help  show this help

Environment: NODE_AGENT_UNIT (default wiresploit-node-agent.service).
EOF
}

is_confirmed=0
while (($#)); do
    case "$1" in
    --yes) is_confirmed=1 ;;
    -h | --help)
        show_usage
        exit 0
        ;;
    *)
        show_usage >&2
        die "unknown argument: $1"
        ;;
    esac
    shift
done

refuse_sudo unpair.sh
NODE_ROOT="$(find_node_root "$SCRIPT_DIR")" || die "can't find the Node folder (node.conf.example) above $SCRIPT_DIR"
CONF_FILE="$NODE_ROOT/$NODE_CONF_FILE_NAME"

pairing_file="$(read_conf_value "$CONF_FILE" PAIRING_FILE pairing.json)"
[[ -n "$pairing_file" ]] || pairing_file="pairing.json"
[[ "$pairing_file" == /* ]] || pairing_file="$NODE_ROOT/$pairing_file"

if [[ ! -f "$pairing_file" ]]; then
    log_info "Not paired: no $pairing_file."
    exit 0
fi

if ((!is_confirmed)); then
    has_tty || die "no terminal to ask in: run this in a terminal, or pass --yes"
    ask_terminal_yes_no "Delete $pairing_file? The Node forgets its Core and must be paired again." "no" ||
        {
            log_info "Cancelled: nothing deleted."
            exit 0
        }
fi
# A regular file only (checked above), so a bad setting can't remove a folder.
rm -f -- "$pairing_file"
log_info "Deleted $pairing_file."

if command -v systemctl >/dev/null 2>&1 &&
    systemctl list-unit-files "$AGENT_UNIT" 2>/dev/null | grep -q "^$AGENT_UNIT"; then
    if confirm_privileged "$(format_command systemctl restart "$AGENT_UNIT")"; then
        run_as_root systemctl restart "$AGENT_UNIT"
        log_info "Restarted $AGENT_UNIT."
    fi
else
    log_info "No $AGENT_UNIT: restart the agent yourself so it drops the old pairing."
fi
