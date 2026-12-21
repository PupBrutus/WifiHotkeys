# Wifi Hotkeys (Raspberry Pi Pico W + CircuitPython)

A Raspberry Pi Pico W project that:
- exposes a web UI + API over Wi-Fi
- sends USB HID keyboard hotkeys to a connected host
- scans a 4x4 hardware button matrix
- lets you edit command definitions (including hardware button assignment) from the web UI (no code edits required)

## Hardware

### Board
- Raspberry Pi Pico W

### Button matrix wiring (4x4)
Switch numbering is row-major:
- `1 = R1-C1`
- `16 = R4-C4`

GPIO mapping:
- Rows: `GP2 (R1)`, `GP3 (R2)`, `GP4 (R3)`, `GP5 (R4)` (as the PCB in `hardware/` wires them)
- Cols: `GP6 (C1)`, `GP7 (C2)`, `GP8 (C3)`, `GP9 (C4)`

A hand-wired build with the rows the other way round (`GP5 (R1)` ... `GP2 (R4)`) adds
`HOTKEYS_ROWS_REVERSED = 1` to its `settings.toml`, and the button numbers then match the keypad's.

## Software requirements

- CircuitPython installed on Pico W
- Required libraries in `lib/`:
  - `adafruit_hid`
  - `adafruit_httpserver`
  - Wi-Fi stack dependencies used by your CircuitPython build

## Project files

- `code.py` - main app (web server, config API, matrix scan, HID execution)
- `settings.toml` - local device secrets (ignored by git)
- `settings.toml.example` - template for `settings.toml`
- `keyconfig.json` - runtime config generated/updated by app (commands are source of truth)

## settings.toml

Create `settings.toml` from the template:

```bash
cp settings.toml.example settings.toml
```

Then set Wi-Fi and API token:

```toml
CIRCUITPY_WIFI_SSID = "your-ssid"
CIRCUITPY_WIFI_PASSWORD = "your-password"
HOTKEYS_API_TOKEN = "set-a-long-random-token"
```

Notes:
- If `HOTKEYS_API_TOKEN` is empty, API routes are open on your LAN.
- Recommended: always set a non-empty token.
- Optional `HOTKEYS_DEVICE_NAME = "Desk Pad"` replaces the "WiFi Hotkeys" title and heading of the
  web page, to tell several boards apart.
- `settings.toml` is gitignored so credentials are not committed.

## Deploy to Pico W

1. Connect Pico W via USB.
2. Run deploy script (PowerShell on Windows):

```powershell
.\deploy.ps1 -DriveLetter E
```

Optional flags:
- `-SkipSettings` (do not copy `settings.toml`)
- `-CleanLib` (remove target `lib/` before copying)
- `-ReplaceConfig` (overwrite the board's `keyconfig.json` with the repository copy; by default it is copied
  only to a board that has none, so commands saved from the web UI survive a redeploy)
- `-NoMonitor` (skip serial monitoring after deploy)
- `-SerialPort COM7` (force specific serial port for monitoring)
- `-BaudRate 115200` (default baud for monitor)

3. Reboot Pico W.
4. Open serial console and confirm logs:
   - IP address assigned
   - storage check result
   - server started on port `5000`

## First-time web setup

1. Open `http://<pico-ip>:5000/`.
2. In **API Token** section, enter the same token from `settings.toml`.
3. Click **Save Token**.

Token persistence behavior:
- saved in browser cookie (1 year)
- reused automatically on later visits from that browser/device

## Web UI usage

### Run a matrix button from UI
- Click any button in the 1-16 grid.

### Edit commands + hardware button assignments
- Use **Config Editor** JSON.
- Click **Save Config**.

Config schema:

```json
{
  "version": 1,
  "commands": {
    "muteMic": {
      "name": "Mute Mic",
      "description": "Toggle microphone mute",
      "icon": "mic",
      "type": "hotkey",
      "keys": ["CONTROL", "SHIFT", "M"],
      "hardwareButton": 1
    }
  }
}
```

Rules:
- each command can optionally set `hardwareButton` (`1-16`) or `null`/missing for unassigned.
- each hardware button can only be assigned to one command.
- each command can optionally set `hardwareHold` (`1-16`): it runs when that button is **held** (see Tap/hold below).
- `holdMs` (top level, `100-3000`, default `300`) is how long a press must last to count as a hold.
- `whileHeld: true` (hotkey commands only) keeps the command's keys pressed for as long as the button is held,
  then releases them: push-to-talk, or a modifier such as Shift.
- command `type` is currently `"hotkey"`.
- `keys` entries must match valid `adafruit_hid.keycode.Keycode` names.
- old `buttons` array configs are auto-migrated when loaded/saved.

### Tap/hold

A button with no `hardwareHold` command behaves as before: its `hardwareButton` command runs the
moment it is pressed. A button that has a `hardwareHold` command waits to see how long it is held:

- released within `holdMs`: its `hardwareButton` command runs (a tap);
- still down after `holdMs`: its `hardwareHold` command runs once (a hold), and nothing more happens on release;
- a hold-only button (no `hardwareButton` command) ignores short presses.

Example: button 2 toggles video on a tap and is push-to-talk (Ctrl+Space held down) on a hold:

```json
"videoToggle": { "type": "hotkey", "keys": ["CONTROL", "SHIFT", "O"], "hardwareButton": 2 },
"pushToTalk":  { "type": "hotkey", "keys": ["CONTROL", "SPACE"], "whileHeld": true, "hardwareHold": 2 }
```

Only buttons with a hold command wait, so every other button keeps its instant response.

## API reference

All `/api/*` endpoints require token when `HOTKEYS_API_TOKEN` is set.
Legacy compatibility routes also require token when enabled.
Provide token as header:
- `x-api-token: <token>`

### GET `/api/config`
Returns current config.

### POST `/api/config`
Validates + saves config.

Example:

```bash
curl -X POST "http://<pico-ip>:5000/api/config" \
  -H "Content-Type: application/json" \
  -H "x-api-token: <token>" \
  --data @keyconfig.json
```

### POST `/api/execute`
Execute by button or command id. `"hold": true` runs the button's hold command instead of its tap command
(a `whileHeld` command is sent once, as a quick press and release).

```bash
curl -X POST "http://<pico-ip>:5000/api/execute" \
  -H "Content-Type: application/json" \
  -H "x-api-token: <token>" \
  -d '{"button":1}'
```

```bash
curl -X POST "http://<pico-ip>:5000/api/execute" \
  -H "Content-Type: application/json" \
  -H "x-api-token: <token>" \
  -d '{"button":2,"hold":true}'
```

```bash
curl -X POST "http://<pico-ip>:5000/api/execute" \
  -H "Content-Type: application/json" \
  -H "x-api-token: <token>" \
  -d '{"command":"muteMic"}'
```

### POST `/api/message`
Type plain text on host via HID keyboard layout. The message is checked and queued, and the call returns
at once (`{"ok": true, "queued": <key steps>}`); it then types at about 100 keys per second while the
buttons keep working. A message with a character the keyboard layout can't type is rejected before
anything is typed, and a new message is refused (400) while an earlier one still has a lot left to type.

```bash
curl -X POST "http://<pico-ip>:5000/api/message" \
  -H "Content-Type: application/json" \
  -H "x-api-token: <token>" \
  -d '{"msg":"hello from pico"}'
```

## Legacy compatibility routes

- `GET /teams?cmd=<commandId>`
- `GET /message?msg=<text>`

These remain for backward compatibility.

## Runtime behavior

- Non-blocking loop calls `server.poll()` continuously.
- The matrix is scanned in the background by CircuitPython's built-in `keypad.KeyMatrix`, so a busy web
  server cannot make it miss a press. It reports a change once a key has read the same for
  `DEBOUNCE_SCANS` scans `SCAN_INTERVAL_S` apart (about 20 ms); on CircuitPython older than 9.2, which lacks
  that option, it scans every 20 ms instead.
- Presses and releases arrive as timestamped events, which drive tap/hold.
- The row and column pins (`ROW_PINS`, `COL_PINS`) are the only board-specific lines; diodes point from
  the columns to the rows (`columns_to_anodes=True`).

## File handling / persistence

On boot, app verifies writable storage with a temp file check.
- If writable: continues.
- Config file behavior:
  - loads `keyconfig.json` if valid
  - if missing/invalid, regenerates from defaults
  - save operation uses atomic write (`keyconfig.json.tmp` then rename)
- Request limits:
  - JSON request body max: 4096 bytes
  - message text max: 2048 characters

## Troubleshooting

### 401 Unauthorized
- token in UI/API request does not match `HOTKEYS_API_TOKEN` in `settings.toml`
- update token in UI and retry

### Config save fails
- JSON invalid or schema invalid
- check:
  - unique `hardwareButton` and `hardwareHold` values in range `1-16`
  - `holdMs` an integer from 100 to 3000
  - `whileHeld` only on `hotkey` commands
  - valid `keys` names

### Buttons not triggering
- verify row/column wiring matches GP2-9 map
- verify matrix ground/reference wiring
- open serial logs for `Switch X ...` output

### Cannot write config
- CIRCUITPY may be mounted read-only
- host computer may be locking write access
- verify storage check log at boot

## Security notes

- API token is sent over HTTP (not TLS) on LAN.
- Use only on trusted networks.
- Prefer a long random token.
- Rotate token by editing `settings.toml` and rebooting.

## License

MIT (see `LICENSE`)
