"""Draws WifiHotkeysPad.kicad_sch: a 2x8 MX key grid wired as the firmware's 4x4 matrix,
two 1x20 sockets for a Pico W mounted on the back, and two boot-mode slide switches.

Run with: cad run build_schematic.py   (idempotent: parts already placed are kept)
"""
from cad import kicad_sch
from kicode.geometry import Vector2
from kicode.schematic_types import (LocalLabel, NoConnectMarker, SchematicLabelSpinStyle,
                                    SchematicLine, SchematicLineType, SchematicSymbolOrientation,
                                    SchematicText)

SCH = "WifiHotkeysPad.kicad_sch"
G = 2.54

# Pico W pinout (Raspberry Pi Pico W datasheet, pin 1 = GP0 at the USB end).
PICO = {1: "GP0", 2: "GP1", 3: "GND", 4: "GP2", 5: "GP3", 6: "GP4", 7: "GP5", 8: "GND",
        9: "GP6", 10: "GP7", 11: "GP8", 12: "GP9", 13: "GND", 14: "GP10", 15: "GP11",
        16: "GP12", 17: "GP13", 18: "GND", 19: "GP14", 20: "GP15", 21: "GP16", 22: "GP17",
        23: "GND", 24: "GP18", 25: "GP19", 26: "GP20", 27: "GP21", 28: "GND", 29: "GP22",
        30: "RUN", 31: "GP26", 32: "GP27", 33: "AGND", 34: "GP28", 35: "ADC_VREF",
        36: "3V3(OUT)", 37: "3V3_EN", 38: "GND", 39: "VSYS", 40: "VBUS"}
# Firmware (code.py / boot.py): rows GP2-GP5, cols GP6-GP9, WiFi-disable GP15, USB-drive-disable GP18.
NETS = {"GP2": "ROW1", "GP3": "ROW2", "GP4": "ROW3", "GP5": "ROW4",
        "GP6": "COL1", "GP7": "COL2", "GP8": "COL3", "GP9": "COL4",
        "GP15": "WIFI_DIS", "GP18": "USB_DIS"}


def socket_pin(conn, k):
    """J1 pin k is Pico pin k; J2 pin k is Pico pin 41-k (both sockets start at the USB end)."""
    return k if conn == "J1" else 41 - k


def v(x, y):
    return Vector2.from_xy_mm(x, y)


def pin_at(symbol, number):
    pin = next(p for p in symbol.definition.pins if p.number == number)
    return symbol.position + pin.position


def wire(a, b):
    w = SchematicLine()
    w.type = SchematicLineType.SLT_WIRE
    w.start, w.end = a, b
    return w


def label(text, at, left=True):
    lab = LocalLabel()
    if left:
        lab.spin_style = SchematicLabelSpinStyle.SLSS_LEFT
    lab.text.value = text
    lab.text.position = at
    lab.position = at
    return lab


def note(text, at):
    t = SchematicText()
    t.value = text
    t.position = at
    return t


def noconn(at):
    n = NoConnectMarker()
    n.position = at
    return n


with kicad_sch.edit(SCH) as s:
    placed = {sym.reference: sym for sym in s.get_symbols()}
    if "SW1" in placed:
        raise SystemExit("schematic already drawn; delete it to redraw")
    items = []
    pwr = 0

    def gnd_at(at, orientation=None):
        global pwr
        pwr += 1
        s.place_symbol_from_library("wifihotkeys:GND", at, orientation=orientation,
                                    reference=f"#PWR{pwr:02d}")

    # --- Key grid: physical 2 rows x 8 columns, electrically the firmware's 4x4 matrix.
    # Key k (1..16) is firmware switch k: matrix row (k-1)//4, matrix col (k-1)%4.
    X0, Y0, DX, DY = 38.1, 38.1, 25.4, 33.02
    for k in range(1, 17):
        pr, pc = divmod(k - 1, 8)
        mr, mc = divmod(k - 1, 4)
        x, y = X0 + pc * DX, Y0 + pr * DY
        sw = s.place_symbol_from_library("wifihotkeys:SW_Push", v(x, y), reference=f"SW{k}")
        d = s.place_symbol_from_library("wifihotkeys:D", v(x, y + 3 * G), reference=f"D{k}")
        p1, p2 = pin_at(sw, "1"), pin_at(sw, "2")
        da, dk = pin_at(d, "2"), pin_at(d, "1")
        corner = v(p2.x / 1e6, da.y / 1e6)
        items += [label(f"COL{mc + 1}", p1),
                  wire(p2, corner), wire(corner, da),
                  label(f"ROW{mr + 1}", dk)]

    # --- Pico W sockets (on the back of the board).
    for conn, x in (("J1", 101.6), ("J2", 152.4)):
        j = s.place_symbol_from_library("wifihotkeys:Conn_01x20", v(x, 129.54), reference=conn)
        for k in range(1, 21):
            pico_pin = socket_pin(conn, k)
            name = PICO[pico_pin]
            at = pin_at(j, str(k))
            if name == "GND":
                end = v(at.x / 1e6 - 2 * G, at.y / 1e6)
                items.append(wire(at, end))
                gnd_at(end, SchematicSymbolOrientation.SSO_270)
            elif name in NETS:
                items.append(label(NETS[name], at))
            else:
                items.append(noconn(at))
            items.append(note(f"Pico {pico_pin} {name}", v(x + 3 * G, at.y / 1e6)))
    items.append(note("Pico W plugs into J1+J2 on the BACK of the board, component side facing away.\n"
                      "J1 = Pico pins 1-20, J2 = Pico pins 40-21 (pin 1 of both at the USB end).",
                      v(91.44, 99.06)))

    # --- Boot-mode slide switches: common to the GPIO, position A to GND (firmware reads active low).
    for ref, net, y, text in (("SW17", "WIFI_DIS", 124.46, "WiFi disable (GP15, read at boot)"),
                              ("SW18", "USB_DIS", 152.4, "CIRCUITPY drive disable (GP18, boot.py)")):
        sw = s.place_symbol_from_library("wifihotkeys:SW_SPDT", v(50.8, y), reference=ref)
        items.append(label(net, pin_at(sw, "2")))
        a = pin_at(sw, "1")
        end = v(a.x / 1e6 + 2 * G, a.y / 1e6)
        items.append(wire(a, end))
        gnd_at(end)
        if ref == "SW17":                     # ground enters through the Pico socket: flag it as driven
            flag = v(a.x / 1e6 + 4 * G, a.y / 1e6)
            items.append(wire(end, flag))
            s.place_symbol_from_library("wifihotkeys:PWR_FLAG", flag, reference="#FLG01")
        items.append(noconn(pin_at(sw, "3")))
        items.append(note(text, v(38.1, y - 7.62)))

    # --- Mounting holes.
    for i in range(1, 4):
        s.place_symbol_from_library("wifihotkeys:MountingHole", v(127.0 + (i - 1) * 12.7, 185.42),
                                    reference=f"H{i}")

    s.create_items(items)

# Notes read left to right from their anchor (KiCad centres a new text by default).
txt = open(SCH, encoding="utf-8").read()
import re
txt = re.sub(r'(\(text "[^"]*"\s*\(exclude_from_sim no\)\s*\(at [^)]*\)\s*\(effects\s*\(font\s*\(size [^)]*\)\s*\))(\s*\))',
             r'\1 (justify left)\2', txt)
open(SCH, "w", encoding="utf-8").write(txt)
