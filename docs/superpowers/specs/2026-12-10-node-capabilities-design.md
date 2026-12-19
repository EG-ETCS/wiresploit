# Node capabilities design

## Context
A Node can do more than onboard bus capture: USB Bluetooth, UART cables, Wi-Fi
dongles and Ubertooth can add more. Today `GET /api/v1/node` sends a hardcoded
`capture` block (`node/agent/node_agent.py:93`). Nothing detects hardware, and
Core ignores capabilities. Goal: detect at start and on plug or unplug, and report
once per change. Core uses the list to (1) show it in a Capabilities tab, (2) limit
the capture settings, and (3) refuse a start that needs missing capability.

Decisions with the user:
- Universal detection by Linux device class, with no device table.
- Unclassed USB devices (Ubertooth) are shown by name only.
- Poll `/sys` every 2 s. pyudev and udev rules were rejected after a comparison.
- All three Core uses are in scope.
- UI word "Capabilities", in a dedicated tab only.
- Only onboard capture exists. Everything else is shown with
  `capture_supported: false`.

## Detection sources
| Linux folder | `kind` |
|---|---|
| `/sys/class/net/<if>` (not `lo`); `wireless/` gives Wi-Fi | `network` |
| `/sys/class/bluetooth/hciN` (skip names with `:`) | `bluetooth` |
| `/sys/class/tty/ttyUSB*`, `ttyACM*`, `ttyAMA*` | `serial` |
| `/sys/class/spi_master/*`, `/sys/bus/i2c/devices/i2c-N` (adapters only; `/sys/class/i2c-adapter` is missing on Pi OS Trixie) | `spi`, `i2c` |
| `/sys/bus/usb/devices/*` not claimed above, hubs skipped | `usb` (name only) |
| pi5la binary plus `/dev/pio0` | `logic_analyzer`, `id: onboard` |

USB fields (`usb_id`, `product`, `serial`, `usb_path`) come from following the
`device` symlink up to the folder with `idVendor`. `driver` comes from the
`driver` symlink. `uplink` is matched from `local_address()`'s IP. A spike on a
real Linux PC found eth, Wi-Fi, Intel BT (`8087:0aaa` via btusb), and unclassed
USB devices (Logitech receiver, webcam) correctly.

## Protocol
`capabilities_rev` is the first 12 hex digits of the sha256 of the canonical list.
The Node status always carries the rev. The full list goes with `reason: start`,
and whenever Core's 2xx reply `capabilities_rev` differs from the current one.
Core keeps the list in memory, so after a restart it answers `null` and gets the
list again. `GET /node` returns the list too.
