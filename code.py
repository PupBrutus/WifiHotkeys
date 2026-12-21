import json
import os
import time

import board
import busio
import digitalio
import keypad
import socketpool
import supervisor
import usb_hid
import wifi
from adafruit_hid.keyboard import Keyboard
from adafruit_hid.keyboard_layout_us import KeyboardLayoutUS
from adafruit_hid.keycode import Keycode
from adafruit_httpserver import GET, POST, Request, Response, Server


CONFIG_PATH = "keyconfig.json"
PORT = 5000
# Key scanning (CircuitPython's keypad module scans in the background, so a busy web
# server can't make it miss a press). A change is reported once a key has read the same
# for DEBOUNCE_SCANS scans, SCAN_INTERVAL_S apart: about 20 ms.
SCAN_INTERVAL_S = 0.005
DEBOUNCE_SCANS = 4
# Tap/hold: a button with a hold command runs its tap command if released within
# holdMs (from the config), or its hold command once it has been held that long.
DEFAULT_HOLD_MS = 300
MIN_HOLD_MS = 100
MAX_HOLD_MS = 3000
API_TOKEN = os.getenv("HOTKEYS_API_TOKEN")
AP_SSID = os.getenv("WIFI_AP_SSID") or "WiFiHotkeys"
# Shown as the web page's title and heading, to tell boards apart.
DEVICE_NAME = str(os.getenv("HOTKEYS_DEVICE_NAME") or "").strip() or "WiFi Hotkeys"
AP_PASSWORD = os.getenv("WIFI_AP_PASSWORD")
MAX_JSON_BODY_BYTES = 4096
MAX_MESSAGE_CHARS = 2048

HTTP_STATUS_PHRASES = {
    200: "OK",
    400: "Bad Request",
    401: "Unauthorized",
    404: "Not Found",
    500: "Internal Server Error",
}

# The only board-specific lines: change these pin names to move to another board
# (an ESP32-S3, say). Diodes point from the columns to the rows (anodes on the column side).
# Rows are listed R1..R4: R1 on GP2 ... R4 on GP5, as the PCB in hardware/ wires them. A build
# wired the other way round (R1 on GP5 ... R4 on GP2) sets HOTKEYS_ROWS_REVERSED = 1 in
# settings.toml, so button numbers still match the keypad's.
ROW_PINS = [board.GP2, board.GP3, board.GP4, board.GP5]
if str(os.getenv("HOTKEYS_ROWS_REVERSED") or "").strip().lower() in ("1", "true", "yes"):
    ROW_PINS.reverse()
COL_PINS = [board.GP6, board.GP7, board.GP8, board.GP9]
BUTTON_COUNT = len(ROW_PINS) * len(COL_PINS)

# The CIRCUITPY-drive switch is read in boot.py (its own USB_DISABLE_PIN); kept here to match it
# and the PCB (SW18 on GP18).
USB_DISABLE_PIN = board.GP18
WIFI_DISABLE_PIN = board.GP15


DEFAULT_CONFIG = {
    "version": 1,
    "holdMs": DEFAULT_HOLD_MS,
    "commands": {
        "muteMic": {
            "name": "Mute Mic",
            "description": "Toggle microphone mute",
            "icon": "mic",
            "type": "hotkey",
            "keys": ["CONTROL", "SHIFT", "M"],
            "hardwareButton": 1,
        },
        "videoToggle": {
            "name": "Toggle Video",
            "description": "Toggle camera on/off",
            "icon": "video",
            "type": "hotkey",
            "keys": ["CONTROL", "SHIFT", "O"],
            "hardwareButton": 2,
        },
        "joinFromOutlook": {
            "name": "Join from Outlook",
            "description": "Join meeting from Outlook",
            "icon": "calendar",
            "type": "hotkey",
            "keys": ["ALT", "SHIFT", "J"],
            "hardwareButton": 3,
        },
        "acceptAudioOnly": {
            "name": "Accept Audio Only",
            "description": "Answer call with audio only",
            "icon": "phone",
            "type": "hotkey",
            "keys": ["CONTROL", "SHIFT", "S"],
            "hardwareButton": 4,
        },
        "acceptAudioVideo": {
            "name": "Accept Audio/Video",
            "description": "Answer call with video",
            "icon": "video_call",
            "type": "hotkey",
            "keys": ["CONTROL", "SHIFT", "A"],
            "hardwareButton": 5,
        },
        "disconnect": {
            "name": "Disconnect",
            "description": "Hang up call",
            "icon": "hangup",
            "type": "hotkey",
            "keys": ["CONTROL", "SHIFT", "H"],
            "hardwareButton": 6,
        },
        "altTabHold": {
            "name": "Alt Tab Hold",
            "description": "Hold Alt and tap Tab until idle",
            "icon": "switch",
            "type": "hold",
            "holdKey": "ALT",
            "tapKey": "TAB",
            "holdDelayMs": 3000,
            "hardwareButton": 16,
        },
    },
}

keyboard = Keyboard(usb_hid.devices)
keyboard_layout = KeyboardLayoutUS(keyboard)


def read_switch_active_low(pin):
    switch = digitalio.DigitalInOut(pin)
    switch.switch_to_input(pull=digitalio.Pull.UP)
    value = not switch.value
    switch.deinit()
    return value


def deep_copy_default_config():
    return json.loads(json.dumps(DEFAULT_CONFIG))


def html_escape(text):
    """Text made safe to place in HTML: &, <, >, and quotes become entities."""
    for raw, entity in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;"), ("'", "&#39;")):
        text = text.replace(raw, entity)
    return text


def normalize_status(status):
    if isinstance(status, int):
        return (status, HTTP_STATUS_PHRASES.get(status, ""))
    return status


def json_response(request, payload, status=200):
    body = json.dumps(payload)
    return Response(
        request,
        body,
        content_type="application/json",
        status=normalize_status(status),
    )


def load_json_request(request, max_bytes):
    if hasattr(request, "json"):
        try:
            payload = request.json()
            payload_size = len(json.dumps(payload))
            if payload_size > max_bytes:
                raise ValueError("Request body too large")
            return payload
        except Exception:
            pass

    body = getattr(request, "body", None)
    if body is None:
        raise ValueError("Missing body")
    if isinstance(body, bytes):
        if len(body) > max_bytes:
            raise ValueError("Request body too large")
        body = body.decode("utf-8")
    elif len(body) > max_bytes:
        raise ValueError("Request body too large")
    if not body:
        raise ValueError("Empty body")
    return json.loads(body)


def is_authorized(request):
    if not API_TOKEN:
        return True

    header_token = None
    try:
        header_token = request.headers.get("x-api-token")
    except Exception:
        header_token = None

    query_token = request.query_params.get("token") if request.query_params else None
    return header_token == API_TOKEN or query_token == API_TOKEN


def validate_command(command_id, spec):
    if not isinstance(command_id, str) or not command_id:
        return False, "Command id must be a non-empty string"
    if not isinstance(spec, dict):
        return False, "Command spec must be an object"
    command_type = spec.get("type")
    if command_type == "hotkey":
        keys = spec.get("keys")
        if not isinstance(keys, list) or not keys:
            return False, "Command keys must be a non-empty list"
        if len(keys) > 6:
            return False, "Command keys list too long"
        for key_name in keys:
            if not isinstance(key_name, str) or not key_name:
                return False, "Invalid key name in command"
            if not hasattr(Keycode, key_name.upper()):
                return False, "Unknown key name: {}".format(key_name)
    elif command_type == "hold":
        hold_key = spec.get("holdKey")
        tap_key = spec.get("tapKey")
        hold_delay_ms = spec.get("holdDelayMs")
        if not isinstance(hold_key, str) or not hold_key:
            return False, "holdKey must be a non-empty string"
        if not isinstance(tap_key, str) or not tap_key:
            return False, "tapKey must be a non-empty string"
        if not hasattr(Keycode, hold_key.upper()):
            return False, "Unknown holdKey: {}".format(hold_key)
        if not hasattr(Keycode, tap_key.upper()):
            return False, "Unknown tapKey: {}".format(tap_key)
        if not isinstance(hold_delay_ms, int) or hold_delay_ms <= 0:
            return False, "holdDelayMs must be a positive integer"
    else:
        return False, "Unsupported command type"
    name = spec.get("name", "")
    if name and not isinstance(name, str):
        return False, "Command name must be a string"
    description = spec.get("description", "")
    if description and not isinstance(description, str):
        return False, "Command description must be a string"
    icon = spec.get("icon", "")
    if icon and not isinstance(icon, str):
        return False, "Command icon must be a string"
    for field in ("hardwareButton", "hardwareHold"):
        button = spec.get(field, None)
        if button is None:
            continue
        if not isinstance(button, int) or isinstance(button, bool):
            return False, "{} must be an integer or null".format(field)
        if button < 1 or button > BUTTON_COUNT:
            return False, "{} must be in range 1-{}".format(field, BUTTON_COUNT)
    while_held = spec.get("whileHeld", False)
    if not isinstance(while_held, bool):
        return False, "whileHeld must be true or false"
    if while_held and command_type != "hotkey":
        return False, "whileHeld only applies to hotkey commands"
    return True, ""


def normalize_config(config):
    if not isinstance(config, dict):
        raise ValueError("Config must be an object")
    commands = config.get("commands")
    if not isinstance(commands, dict):
        raise ValueError("Config.commands must be an object")

    if isinstance(config.get("buttons"), list):
        button_lookup = {}
        for index, button in enumerate(config["buttons"]):
            if not isinstance(button, dict):
                continue
            command_id = button.get("command", "")
            if command_id:
                button_lookup[command_id] = index + 1
        for command_id, spec in commands.items():
            if not isinstance(spec, dict):
                continue
            if "hardwareButton" not in spec and command_id in button_lookup:
                spec["hardwareButton"] = button_lookup[command_id]
            if "name" not in spec and isinstance(spec.get("label"), str):
                spec["name"] = spec["label"]

    for spec in commands.values():
        if not isinstance(spec, dict):
            continue
        if "name" not in spec and isinstance(spec.get("label"), str):
            spec["name"] = spec["label"]
        if "label" in spec:
            del spec["label"]

    return {
        "version": config.get("version", 1),
        "holdMs": config.get("holdMs", DEFAULT_HOLD_MS),
        "commands": commands,
    }


def validate_config(config):
    if not isinstance(config, dict):
        return False, "Config must be an object"

    commands = config.get("commands")
    if not isinstance(commands, dict):
        return False, "Config.commands must be an object"

    hold_ms = config.get("holdMs", DEFAULT_HOLD_MS)
    if not isinstance(hold_ms, int) or isinstance(hold_ms, bool) or not MIN_HOLD_MS <= hold_ms <= MAX_HOLD_MS:
        return False, "holdMs must be an integer from {} to {}".format(MIN_HOLD_MS, MAX_HOLD_MS)

    assigned = {"hardwareButton": {}, "hardwareHold": {}}
    for command_id, spec in commands.items():
        ok, message = validate_command(command_id, spec)
        if not ok:
            return False, message
        for field, taken in assigned.items():
            button = spec.get(field, None)
            if button is None:
                continue
            if button in taken:
                return False, "{} {} assigned to multiple commands".format(field, button)
            taken[button] = command_id

    return True, ""


def save_config(config):
    normalized = normalize_config(config)
    ok, message = validate_config(normalized)
    if not ok:
        raise ValueError(message)

    temp_path = CONFIG_PATH + ".tmp"
    with open(temp_path, "w") as config_file:
        config_file.write(json.dumps(normalized))
    os.rename(temp_path, CONFIG_PATH)


def load_config():
    try:
        with open(CONFIG_PATH, "r") as config_file:
            loaded = normalize_config(json.loads(config_file.read()))
        ok, message = validate_config(loaded)
        if ok:
            return loaded
        print("Invalid config, resetting to default:", message)
    except Exception as error:
        print("Config load fallback:", error)

    fallback = deep_copy_default_config()
    try:
        save_config(fallback)
    except Exception as error:
        # boot.py leaves storage read-only while the CIRCUITPY drive is enabled: run on the
        # defaults in memory rather than stopping before the server and keypad start.
        print("Default config not saved (storage read-only?):", error)
    return fallback


def validate_storage_writable():
    test_path = "_writetest.tmp"
    try:
        with open(test_path, "w") as test_file:
            test_file.write("ok")
        with open(test_path, "r") as test_file:
            if test_file.read() != "ok":
                return False, "Read/write mismatch"
        os.remove(test_path)
        return True, "Writable"
    except Exception as error:
        return False, str(error)


# ---- Keys held down on purpose ----
# Several things can hold keys at once: whileHeld buttons, the Alt-Tab hold, and {KEY:DOWN}
# message tokens. Each holder takes a reference on its keycodes, and a key is let go only when
# nothing holds it any more. One-shot presses release only the keys nobody holds, so they can't
# cut off push-to-talk or a modifier another button is holding (adafruit_hid's send() and
# write() release every key, so they are not used).
held_refs = {}  # keycode -> number of holders


def press_keys(keycodes):
    """Press keycodes. The HID report holds at most six non-modifier keys; on that rollover
    error, undo the keys this call added and raise ValueError."""
    try:
        keyboard.press(*keycodes)
    except ValueError:
        stray = [k for k in keycodes if not held_refs.get(k)]
        if stray:
            keyboard.release(*stray)
        raise ValueError("Too many keys held at once")


def hold_keys(keycodes):
    press_keys(keycodes)
    for k in keycodes:
        held_refs[k] = held_refs.get(k, 0) + 1


def unhold_keys(keycodes):
    free = []
    for k in keycodes:
        count = held_refs.get(k, 0) - 1
        if count > 0:
            held_refs[k] = count
        else:
            held_refs.pop(k, None)
            free.append(k)
    if free:
        keyboard.release(*free)


def tap_keys(keycodes):
    """Press and release keycodes, leaving down any that a holder still needs."""
    press_keys(keycodes)
    free = [k for k in keycodes if not held_refs.get(k)]
    if free:
        keyboard.release(*free)


def execute_command(command_id):
    command = config["commands"].get(command_id)
    if not command:
        return False, "Unknown command"
    command_type = command.get("type")
    if command_type == "hotkey":
        keycodes = []
        for key_name in command.get("keys", []):
            keycode = getattr(Keycode, key_name.upper(), None)
            if keycode is None:
                return False, "Invalid key in command"
            keycodes.append(keycode)

        try:
            tap_keys(keycodes)
        except ValueError as error:
            return False, str(error)
        time.sleep(0.08)
        return True, "ok"
    if command_type == "hold":
        return execute_hold_command(command_id, command)
    return False, "Unsupported command type"


def get_button_mapping(field="hardwareButton"):
    """Button number -> command id, for taps (hardwareButton) or holds (hardwareHold)."""
    button_to_command = {}
    for command_id, spec in config["commands"].items():
        hardware_button = spec.get(field, None)
        if hardware_button is not None:
            button_to_command[hardware_button] = command_id
    return button_to_command


def execute_button(button_number, hold=False):
    """Run a button's tap command, or its hold command with hold=True (the API's way to
    trigger either gesture remotely; a whileHeld command is sent once here)."""
    if button_number < 1 or button_number > BUTTON_COUNT:
        return False, "Button out of range"
    command_id = get_button_mapping("hardwareHold" if hold else "hardwareButton").get(button_number, "")
    if not command_id:
        return False, "No {} command assigned".format("hold" if hold else "tap")
    return execute_command(command_id)


# ---- Tap/hold for the physical buttons ----
# supervisor.ticks_ms() (and keypad event timestamps) wrap every 2**29 ms; compare them with
# ticks_diff, never by subtraction alone.
TICKS_PERIOD = 1 << 29
TICKS_MAX = TICKS_PERIOD - 1
TICKS_HALF = TICKS_PERIOD // 2


def ticks_diff(later, earlier):
    diff = (later - earlier) & TICKS_MAX
    return ((diff + TICKS_HALF) & TICKS_MAX) - TICKS_HALF


pending_holds = {}   # button -> ticks when pressed, for buttons waiting to see tap vs hold
held_keys = {}       # button -> keycodes kept pressed by a whileHeld command until release


def command_keycodes(command_id):
    command = config["commands"].get(command_id) or {}
    keycodes = [getattr(Keycode, name.upper(), None) for name in command.get("keys", [])]
    return keycodes if keycodes and None not in keycodes else None


def start_command(button_number, command_id):
    """Run a command for a physical press: a whileHeld hotkey keeps its keys down until the
    button is released, anything else runs once."""
    command = config["commands"].get(command_id) or {}
    if command.get("whileHeld") and command.get("type") == "hotkey":
        keycodes = command_keycodes(command_id)
        if keycodes is None:
            return False, "Invalid key in command"
        try:
            hold_keys(keycodes)
        except ValueError as error:
            return False, str(error)
        held_keys[button_number] = keycodes
        return True, "held"
    return execute_command(command_id)


def report(button_number, gesture, result):
    ok, message = result
    if ok:
        print("Switch {} {}: {}".format(button_number, gesture, message))
    else:
        print("Switch {} {} failed: {}".format(button_number, gesture, message))


def on_button_pressed(button_number, ticks):
    if button_number in get_button_mapping("hardwareHold"):
        pending_holds[button_number] = ticks    # decide tap or hold later
        return
    command_id = get_button_mapping().get(button_number)
    if command_id:
        report(button_number, "press", start_command(button_number, command_id))


def on_button_released(button_number):
    keycodes = held_keys.pop(button_number, None)
    if keycodes:
        unhold_keys(keycodes)
        return
    if pending_holds.pop(button_number, None) is not None:
        command_id = get_button_mapping().get(button_number)   # released early: a tap
        if command_id:
            report(button_number, "tap", execute_command(command_id))


def process_pending_holds(now_ticks):
    hold_ms = config.get("holdMs", DEFAULT_HOLD_MS)
    for button_number, pressed_at in list(pending_holds.items()):
        if ticks_diff(now_ticks, pressed_at) >= hold_ms:
            del pending_holds[button_number]
            command_id = get_button_mapping("hardwareHold").get(button_number)
            if command_id:
                report(button_number, "hold", start_command(button_number, command_id))


def release_all_buttons():
    """Let go of everything: pending taps/holds, whileHeld buttons, the Alt-Tab hold and any
    {KEY:DOWN} left by a message (a message still typing is cancelled). Used on config changes
    and to recover from key errors."""
    pending_holds.clear()
    held_keys.clear()
    cancel_message()
    release_all_holds()
    held_refs.clear()
    message_held.clear()
    keyboard.release_all()


# ---- Typing messages ----
# A message is parsed into key steps up front (so an unsupported character is rejected before
# anything is typed), then typed one step every MESSAGE_STEP_MS from the main loop. Key scanning,
# holds and the web server keep running while a long message types.
MESSAGE_STEP_MS = 10
MAX_QUEUED_STEPS = 2 * MAX_MESSAGE_CHARS
message_steps = []      # (action, keycodes): action is "tap", "hold" or "unhold"
message_held = {}       # keycode -> holds taken by {KEY:DOWN} and not yet let go by {KEY:UP}
message_next = 0        # index of the next step to type
message_last_ticks = 0


def parse_message(text):
    """Text to key steps. {KEY} taps a key, {KEY:DOWN} / {KEY:UP} hold and release it; an
    unknown key name in braces is skipped, and a '{' with no closing '}' is typed as is."""
    steps = []
    i = 0
    while i < len(text):
        close_idx = text.find('}', i) if text[i] == '{' else -1
        if close_idx == -1:
            steps.append(("tap", tuple(keyboard_layout.keycodes(text[i]))))
            i += 1
            continue
        token = text[i + 1:close_idx]
        action = "tap"
        key_name = token
        if ':' in token:
            key_name, action = token.split(':', 1)
            action = {"DOWN": "hold", "UP": "unhold"}.get(action.strip().upper())
        keycode = getattr(Keycode, key_name.strip().upper(), None)
        if keycode is not None and action:
            steps.append((action, (keycode,)))
        i = close_idx + 1
    return steps


def send_text_message(text):
    """Queue text to be typed; returns the number of key steps queued."""
    global message_steps, message_next, message_last_ticks
    steps = parse_message(text)
    pending = len(message_steps) - message_next
    if pending + len(steps) > MAX_QUEUED_STEPS:
        raise ValueError("Still typing an earlier message; try again shortly")
    if pending == 0:
        # Start timing from now: ticks_ms starts near its wrap point at power-on and wraps every
        # few days, so a stale timestamp could otherwise hold the first step back.
        message_last_ticks = (supervisor.ticks_ms() - MESSAGE_STEP_MS) & TICKS_MAX
    if message_next:
        message_steps = message_steps[message_next:]
        message_next = 0
    message_steps.extend(steps)
    return len(steps)


def process_message_queue(now_ticks):
    """Type the next queued step once MESSAGE_STEP_MS has passed since the last one."""
    global message_next, message_last_ticks
    if message_next >= len(message_steps):
        return
    if ticks_diff(now_ticks, message_last_ticks) < MESSAGE_STEP_MS:
        return
    action, keycodes = message_steps[message_next]
    message_next += 1
    message_last_ticks = now_ticks
    if message_next >= len(message_steps):
        message_steps.clear()
        message_next = 0
    try:
        run_message_step(action, list(keycodes))
    except ValueError as error:
        print("Message key skipped:", error)


def run_message_step(action, keycodes):
    """Type one message step. {KEY:UP} lets go only of a hold that a {KEY:DOWN} of a message
    took; an UP with no matching DOWN is skipped, so it can't release a key that a whileHeld
    button or the Alt-Tab hold is holding."""
    if action == "tap":
        tap_keys(keycodes)
    elif action == "hold":
        hold_keys(keycodes)
        for k in keycodes:
            message_held[k] = message_held.get(k, 0) + 1
    else:
        owned = [k for k in keycodes if message_held.get(k)]
        if len(owned) < len(keycodes):
            print("Message key-up skipped: no matching key-down in a message")
        for k in owned:
            count = message_held[k] - 1
            if count > 0:
                message_held[k] = count
            else:
                del message_held[k]
        if owned:
            unhold_keys(owned)


def cancel_message():
    global message_next
    message_steps.clear()
    message_next = 0


hold_states = {}


def execute_hold_command(command_id, command):
    hold_key_name = command.get("holdKey", "")
    tap_key_name = command.get("tapKey", "")
    hold_delay_ms = command.get("holdDelayMs", 0)

    hold_keycode = getattr(Keycode, hold_key_name.upper(), None)
    tap_keycode = getattr(Keycode, tap_key_name.upper(), None)
    if hold_keycode is None or tap_keycode is None:
        return False, "Invalid holdKey/tapKey"

    state = hold_states.get(command_id)
    if not state or not state.get("active"):
        try:
            hold_keys([hold_keycode])
        except ValueError as error:
            return False, str(error)
        state = {
            "active": True,
            "hold_keycode": hold_keycode,
            "last_press_ms": 0,
            "hold_delay_ms": hold_delay_ms,
        }
        hold_states[command_id] = state

    try:
        tap_keys([tap_keycode])
    except ValueError as error:
        return False, str(error)

    now_ms = int(time.monotonic() * 1000)
    state["last_press_ms"] = now_ms
    state["hold_delay_ms"] = hold_delay_ms
    return True, "ok"


def process_hold_timers(now_ms):
    to_release = []
    for command_id, state in hold_states.items():
        if not state.get("active"):
            continue
        hold_delay_ms = state.get("hold_delay_ms", 0)
        if hold_delay_ms <= 0:
            continue
        if now_ms - state.get("last_press_ms", 0) >= hold_delay_ms:
            to_release.append(command_id)

    for command_id in to_release:
        state = hold_states.get(command_id)
        if not state or not state.get("active"):
            continue
        unhold_keys([state.get("hold_keycode")])
        state["active"] = False


def release_all_holds():
    for state in hold_states.values():
        if state.get("active"):
            unhold_keys([state.get("hold_keycode")])
            state["active"] = False




WIFI_CONNECT_ATTEMPTS = 4
WIFI_RETRY_DELAY_S = 2


def connect_wifi():
    # Right after a reset the radio can miss the network on its first join ("No network with
    # that ssid") though it is in range, so try a few times before falling back to the AP.
    ssid = os.getenv("CIRCUITPY_WIFI_SSID")
    password = os.getenv("CIRCUITPY_WIFI_PASSWORD")
    for attempt in range(1, WIFI_CONNECT_ATTEMPTS + 1):
        try:
            if hasattr(wifi.radio, "enabled"):
                wifi.radio.enabled = True
            wifi.radio.connect(ssid, password)
            print("My MAC addr:", [hex(i) for i in wifi.radio.mac_address])
            print("My IP address is", wifi.radio.ipv4_address)
            return True
        except Exception as error:
            print("WiFi connect attempt %d/%d failed: %s" % (attempt, WIFI_CONNECT_ATTEMPTS, error))
            if attempt < WIFI_CONNECT_ATTEMPTS:
                time.sleep(WIFI_RETRY_DELAY_S)
    return False


def start_fallback_ap():
    if AP_PASSWORD is None or len(AP_PASSWORD) < 8:
        print("Fallback AP password missing or too short; AP not started")
        return False
    try:
        wifi.radio.start_ap(AP_SSID, AP_PASSWORD)
        print("Fallback AP started:", AP_SSID)
        print("AP IP address is", wifi.radio.ipv4_address_ap)
        return True
    except Exception as error:
        print("Fallback AP start failed:", error)
        return False


def start_server():
    global server
    pool = socketpool.SocketPool(wifi.radio)
    server = Server(pool, debug=False)
    register_routes(server)
    address = wifi.radio.ipv4_address or wifi.radio.ipv4_address_ap
    if address is None:
        server = None
        print("Server not started: no network address")
        return
    server.start(str(address), PORT)
    print("Server started on", address)


def stop_server():
    global server
    if server is None:
        return
    try:
        server.stop()
    except Exception as error:
        print("Server stop error:", error)
    server = None


def register_routes(http_server):

    @http_server.route("/", GET)
    def base(request: Request):
        html_content = """
        <html>
        <head>
            <title>__DEVICE_NAME__</title>
            <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">
            <style>
            body { font-family: Arial, sans-serif; margin: 0; background: #111; color: #eee; }
            .wrap { max-width: 980px; margin: 0 auto; padding: 14px; }
            h1, h2 { margin: 8px 0; }
            .collapsible { background: #222; color: #fff; border: 1px solid #444; border-radius: 6px; padding: 12px; cursor: pointer; user-select: none; }
            .collapsible:hover { background: #2a2a2a; }
            .collapsible.active { background: #333; }
            .collapsible::before { content: '> '; display: inline-block; transition: transform 0.2s; }
            .collapsible.active::before { transform: rotate(90deg); }
            .content { max-height: 0; overflow: hidden; transition: max-height 0.3s ease-out; }
            .content.show { max-height: 1000px; }
            .grid { display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 8px; }
            .cell { display: flex; flex-direction: column; gap: 4px; }
            .btn { background: #222; color: #fff; border: 1px solid #444; border-radius: 8px; min-height: 70px; }
            .holdbtn { background: #1a1a2a; color: #bbf; border: 1px solid #446; border-radius: 6px; font-size: 12px; }
            .btn:active { transform: scale(0.98); }
            textarea { width: 100%; min-height: 230px; background: #181818; color: #eee; border: 1px solid #444; border-radius: 6px; }
            input, button { padding: 8px; }
            .row { display: flex; gap: 8px; margin: 8px 0; }
            .row > * { flex: 1; }
            @media (max-width: 640px) { .grid { grid-template-columns: repeat(2, minmax(0,1fr)); } }
            </style>
        </head>
        <body>
            <div class=\"wrap\">
            <h1>__DEVICE_NAME__</h1>
            <p id=\"status\">Loading config...</p>

            <div class=\"collapsible active\" onclick=\"toggleCollapsible(this)\">Button Matrix (1-16)</div>
            <div class=\"content show\">
                <div id=\"buttonGrid\" class=\"grid\"></div>
            </div>
            
            <div class=\"collapsible\" onclick=\"toggleCollapsible(this)\">API Token</div>
            <div class=\"content show\">
                <div class=\"row\">
                    <input id=\"apiToken\" type=\"password\" placeholder=\"Enter API token\" />
                <button onclick=\"saveToken()\">Save Token</button>
                <button onclick=\"clearToken()\">Clear Token</button>
                </div>
            </div>


            <div class=\"collapsible\" onclick=\"toggleCollapsible(this)\">Config Editor</div>
            <div class=\"content\">
                <p>Edit command JSON (name/icon/description/keys/hardwareButton), then Save.
                Tap/hold: give a command <code>hardwareHold: N</code> to run it when button N is held
                for <code>holdMs</code> (top level, default 300); button N's <code>hardwareButton</code> command then runs on a short tap.
                <code>whileHeld: true</code> on a hotkey keeps its keys down until the button is released (push-to-talk, modifiers).</p>
                <textarea id=\"configEditor\"></textarea>
                <div class=\"row\">
                <button onclick=\"reloadConfig()\">Reload</button>
                <button onclick=\"saveConfig()\">Save Config</button>
                </div>
            </div>

            <div class=\"collapsible\" onclick=\"toggleCollapsible(this)\">Type Message</div>
            <div class=\"content\">
                <div class=\"row\">
                <input id=\"msg\" placeholder=\"Message\" />
                <button id=\"sendMsgBtn\" onclick=\"sendMessage()\">Send</button>
                </div>
            </div>

            </div>

            <script>
            let currentConfig = null;

            function toggleCollapsible(element) {
                element.classList.toggle('active');
                element.nextElementSibling.classList.toggle('show');
            }

            function setStatus(message) {
                document.getElementById('status').innerText = message;
            }

            function setCookie(name, value, days) {
                const expires = new Date(Date.now() + (days * 24 * 60 * 60 * 1000)).toUTCString();
                document.cookie = name + '=' + encodeURIComponent(value) + '; expires=' + expires + '; path=/; SameSite=Lax';
            }

            function getCookie(name) {
                const prefix = name + '=';
                const parts = document.cookie.split(';');
                for (let i = 0; i < parts.length; i++) {
                const item = parts[i].trim();
                if (item.indexOf(prefix) === 0) {
                    return decodeURIComponent(item.substring(prefix.length));
                }
                }
                return '';
            }

            function clearCookie(name) {
                document.cookie = name + '=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/; SameSite=Lax';
            }

            function getStoredToken() {
                return getCookie('hotkeys_token');
            }

            function tokenHeader() {
                const token = getStoredToken();
                return token ? { 'x-api-token': token } : {};
            }

            function saveToken() {
                const token = document.getElementById('apiToken').value || '';
                if (token) {
                setCookie('hotkeys_token', token, 365);
                } else {
                clearCookie('hotkeys_token');
                }
                setStatus(token ? 'API token saved' : 'API token cleared');
                reloadConfig();
            }

            function clearToken() {
                clearCookie('hotkeys_token');
                document.getElementById('apiToken').value = '';
                setStatus('API token cleared');
                reloadConfig();
            }

            function renderButtons() {
                const grid = document.getElementById('buttonGrid');
                grid.innerHTML = '';
                const buttonToCommand = {};
                const buttonToHold = {};
                const commands = currentConfig.commands || {};
                for (const commandId in commands) {
                const command = commands[commandId] || {};
                const entry = { id: commandId, spec: command };
                if (Number.isInteger(command.hardwareButton) && command.hardwareButton >= 1 && command.hardwareButton <= 16) {
                    buttonToCommand[command.hardwareButton] = entry;
                }
                if (Number.isInteger(command.hardwareHold) && command.hardwareHold >= 1 && command.hardwareHold <= 16) {
                    buttonToHold[command.hardwareHold] = entry;
                }
                }
                for (let i = 0; i < 16; i++) {
                const mapped = buttonToCommand[i + 1];
                const held = buttonToHold[i + 1];
                const cell = document.createElement('div');
                cell.className = 'cell';
                const btn = document.createElement('button');
                btn.className = 'btn';
                const label = mapped ? (mapped.spec.name || mapped.id) : ('Button ' + (i + 1));
                btn.innerText = (i + 1) + ': ' + label;
                btn.onclick = () => executeButton(i + 1, false);
                cell.appendChild(btn);
                if (held) {
                    const holdBtn = document.createElement('button');
                    holdBtn.className = 'holdbtn';
                    holdBtn.innerText = 'Hold: ' + (held.spec.name || held.id);
                    holdBtn.onclick = () => executeButton(i + 1, true);
                    cell.appendChild(holdBtn);
                }
                grid.appendChild(cell);
                }
            }

            async function reloadConfig() {
                const r = await fetch('/api/config', { headers: tokenHeader() });
                const data = await r.json();
                if (!r.ok) {
                setStatus('Config load failed: ' + (data.error || r.status));
                return;
                }
                currentConfig = data;
                document.getElementById('configEditor').value = JSON.stringify(data, null, 2);
                renderButtons();
                setStatus('Config loaded');
            }

            async function saveConfig() {
                try {
                const payload = JSON.parse(document.getElementById('configEditor').value);
                const r = await fetch('/api/config', {
                    method: 'POST',
                    headers: Object.assign({ 'Content-Type': 'application/json' }, tokenHeader()),
                    body: JSON.stringify(payload),
                });
                const data = await r.json();
                if (!r.ok) {
                    setStatus('Save failed: ' + (data.error || r.status));
                    return;
                }
                currentConfig = data.config;
                renderButtons();
                setStatus('Config saved');
                } catch (e) {
                setStatus('Invalid JSON: ' + e);
                }
            }

            async function executeButton(number, hold) {
                const r = await fetch('/api/execute', {
                method: 'POST',
                headers: Object.assign({ 'Content-Type': 'application/json' }, tokenHeader()),
                body: JSON.stringify({ button: number, hold: hold }),
                });
                const data = await r.json();
                if (!r.ok) {
                setStatus('Execute failed: ' + (data.error || r.status));
                return;
                }
                setStatus('Executed button ' + number + (hold ? ' (hold)' : ''));
            }

            let sendInFlight = false;

            async function sendMessage() {
                if (sendInFlight) {
                return;
                }
                const msg = document.getElementById('msg').value;
                if (msg.length > 2048) {
                setStatus('Message too long (max 2048 chars)');
                return;
                }

                const sendBtn = document.getElementById('sendMsgBtn');
                sendInFlight = true;
                sendBtn.disabled = true;

                try {
                const r = await fetch('/api/message', {
                    method: 'POST',
                    headers: Object.assign({ 'Content-Type': 'application/json' }, tokenHeader()),
                    body: JSON.stringify({ msg }),
                });
                const data = await r.json();
                if (!r.ok) {
                    setStatus('Message failed: ' + (data.error || r.status));
                    return;
                }
                setStatus('Message sent');
                } finally {
                sendInFlight = false;
                sendBtn.disabled = false;
                }
            }


            const existingToken = getStoredToken();
            document.getElementById('apiToken').value = existingToken;
            reloadConfig();
            </script>
        </body>
        </html>
        """.replace("__DEVICE_NAME__", html_escape(DEVICE_NAME))
        return Response(request, html_content, content_type="text/html")

    @http_server.route("/api/config", GET)
    def get_config(request: Request):
        if not is_authorized(request):
            return json_response(request, {"error": "Unauthorized"}, status=401)
        return json_response(request, config)

    @http_server.route("/api/config", POST)
    def set_config(request: Request):
        global config
        if not is_authorized(request):
            return json_response(request, {"error": "Unauthorized"}, status=401)

        try:
            payload = load_json_request(request, MAX_JSON_BODY_BYTES)
            normalized = normalize_config(payload)
            ok, message = validate_config(normalized)
            if not ok:
                return json_response(request, {"error": message}, status=400)

            save_config(normalized)
            release_all_holds()
            release_all_buttons()
            config = normalized
            return json_response(request, {"ok": True, "config": config})
        except Exception as error:
            return json_response(request, {"error": str(error)}, status=400)

    @http_server.route("/api/execute", POST)
    def execute_api(request: Request):
        if not is_authorized(request):
            return json_response(request, {"error": "Unauthorized"}, status=401)

        try:
            payload = load_json_request(request, MAX_JSON_BODY_BYTES)
            if "button" in payload:
                button_number = int(payload.get("button"))
                ok, message = execute_button(button_number, hold=payload.get("hold") is True)
            else:
                command_id = payload.get("command", "")
                ok, message = execute_command(command_id)

            if not ok:
                return json_response(request, {"error": message}, status=400)
            return json_response(request, {"ok": True})
        except Exception as error:
            return json_response(request, {"error": str(error)}, status=400)

    @http_server.route("/api/message", POST)
    def message_api(request: Request):
        if not is_authorized(request):
            return json_response(request, {"error": "Unauthorized"}, status=401)

        try:
            payload = load_json_request(request, MAX_JSON_BODY_BYTES)
            msg = payload.get("msg", "")
            if not isinstance(msg, str) or not msg:
                return json_response(request, {"error": "msg must be a non-empty string"}, status=400)
            if len(msg) > MAX_MESSAGE_CHARS:
                return json_response(
                    request,
                    {"error": "msg exceeds {} characters".format(MAX_MESSAGE_CHARS)},
                    status=400,
                )
            queued = send_text_message(msg)
            return json_response(request, {"ok": True, "queued": queued})
        except Exception as error:
            return json_response(request, {"error": str(error)}, status=400)


    # Backward-compatible endpoints.
    @http_server.route("/teams", GET)
    def teams_cmds(request: Request):
        if not is_authorized(request):
            return json_response(request, {"error": "Unauthorized"}, status=401)
        cmd = request.query_params.get("cmd") if request.query_params else ""
        ok, message = execute_command(cmd)
        if not ok:
            return json_response(request, {"error": message}, status=400)
        return json_response(request, {"ok": True})

    @http_server.route("/message", GET)
    def message_cmd(request: Request):
        if not is_authorized(request):
            return json_response(request, {"error": "Unauthorized"}, status=401)
        msg = request.query_params.get("msg") if request.query_params else ""
        if not msg:
            return json_response(request, {"error": "No message provided"}, status=400)
        if len(msg) > MAX_MESSAGE_CHARS:
            return json_response(
                request,
                {"error": "msg exceeds {} characters".format(MAX_MESSAGE_CHARS)},
                status=400,
            )
        try:
            queued = send_text_message(msg)
        except ValueError as error:
            return json_response(request, {"error": str(error)}, status=400)
        return json_response(request, {"ok": True, "queued": queued})


wifi_disabled = read_switch_active_low(WIFI_DISABLE_PIN)
print("WiFi disable switch:", "ON" if wifi_disabled else "OFF")

storage_ok, storage_msg = validate_storage_writable()
print("Storage check:", storage_ok, storage_msg)

config = load_config()


server = None
if not wifi_disabled:
    if connect_wifi():
        start_server()
    elif start_fallback_ap():
        start_server()
    else:
        print("WiFi unavailable: station connect and AP fallback failed")
else:
    print("WiFi disabled via switch")


def make_key_matrix():
    """Background, debounced matrix scanning. Key numbers are row * columns + column, the same
    numbering as hardwareButton - 1."""
    options = dict(columns_to_anodes=True, interval=SCAN_INTERVAL_S, max_events=64)
    try:
        return keypad.KeyMatrix(ROW_PINS, COL_PINS, debounce_threshold=DEBOUNCE_SCANS, **options)
    except TypeError:
        # CircuitPython before 9.2 has no debounce_threshold: scan every 20 ms instead,
        # which keypad's own docs give as its debounce interval.
        options["interval"] = 0.02
        return keypad.KeyMatrix(ROW_PINS, COL_PINS, **options)


def handle_key_event(button_number, pressed, timestamp):
    # Events can queue while a web request runs. Settle holds that came due before this
    # event first, so a long press whose release was queued still counts as a hold.
    process_pending_holds(timestamp)
    if pressed:
        on_button_pressed(button_number, timestamp)
    else:
        on_button_released(button_number)


keys = make_key_matrix()
key_event = keypad.Event()

while True:
    if server is not None:
        try:
            server.poll()
        except Exception as error:
            print("Server poll error:", error)

    # WiFi disable switch is evaluated only at boot.
    if keys.events.overflowed:
        # Events were lost, so presses and releases may no longer pair up. Check before running
        # anything queued: a press whose release was dropped would otherwise look held and fire
        # its hold command (Remove preset, say). Let go of everything, drop the queue unread and
        # rescan (keys still down then report a fresh press).
        print("Key events overflowed; releasing held keys")
        keys.events.clear()
        release_all_buttons()
        keys.reset()
    try:
        while keys.events.get_into(key_event):
            handle_key_event(key_event.key_number + 1, key_event.pressed, key_event.timestamp)
        process_pending_holds(supervisor.ticks_ms())
        process_message_queue(supervisor.ticks_ms())
    except Exception as error:
        # Never let one bad press stop scanning: report it and let go of every held key.
        print("Key handling error:", error)
        release_all_buttons()

    process_hold_timers(int(time.monotonic() * 1000))
    time.sleep(0.005)
