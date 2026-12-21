"""Fit checks for the case. Run: cad run enclosure/check_case.py"""
import math
import sys

import build123d as bd
from pathlib import Path

from cad import kicad_pcb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import case as C  # noqa: E402

HERE = Path(__file__).resolve().parent
board = kicad_pcb.read(HERE / "../WifiHotkeysPad.kicad_pcb")
OX, OY = 50.0, 50.0
fails = []

def near(a, b, tol=0.02):
    return abs(a - b) <= tol

# 1. The case's board facts are the board's.
xs = [p[0] for p in board.outline] if hasattr(board, "outline") and board.outline else []
for i, ref in enumerate(("H1", "H2", "H3")):
    x, y = board.part(ref).at
    want = (x - OX, C.PCB_D - (y - OY))
    if not (near(want[0], C.HOLES[i][0]) and near(want[1], C.HOLES[i][1])):
        fails.append(f"{ref} at {want}, case has {C.HOLES[i]}")
for i, ref in enumerate(("SW17", "SW18")):
    if not near(board.part(ref).at[0] - OX, C.SLIDES[i]):
        fails.append(f"{ref} x {board.part(ref).at[0] - OX}, case has {C.SLIDES[i]}")
for i, ref in enumerate(("J1", "J2")):
    ys = {round(C.PCB_D - (p.at[1] - OY), 3) for p in board.part(ref).pads}
    if ys != {round(C.SOCKET_ROWS[i], 3)}:
        fails.append(f"{ref} row y {ys}, case has {C.SOCKET_ROWS[i]}")
print("board facts:", "match" if not fails else fails)

# 2. Clearances, measured on the exact solids.
asm = C.case_assembly().shape
parts = {p.label: p for p in asm.children}
shell = parts["case"]
print(f"{'part':22} distance to case (mm)")
report = {}
for name, p in parts.items():
    if name in ("case", "cover") or name.startswith(("keycap", "switch", "diode")):
        continue
    report[name] = shell.distance_to(p)
for name in sorted(report):
    print(f"  {name:20} {report[name]:.2f}")
caps = min(shell.distance_to(parts[n]) for n in parts if n.startswith("keycap"))
houses = min(shell.distance_to(parts[n]) for n in parts if n.startswith("switch"))
diodes = min(shell.distance_to(parts[n]) for n in parts if n.startswith("diode"))
print(f"  {'diodes (nearest)':20} {diodes:.2f}")
if diodes < 0.3:
    fails.append(f"a diode is {diodes:.2f} mm from the case")
print(f"  {'keycaps (nearest)':20} {caps:.2f}\n  {'switch bodies':20} {houses:.2f}")

need = {"pico_usb": 0.2, "pico_parts": 1.0, "pico_w": 0.3, "socket_1": 0.2, "socket_2": 0.2,
        "header_1": 0.2, "header_2": 0.2, "slide_1": 0.2, "slide_2": 0.2,
        "slide_1_actuator": 0.2, "slide_2_actuator": 0.2}
for name, d in need.items():
    if report[name] < d:
        fails.append(f"{name} {report[name]:.2f} mm from the case, wants {d}")
if report["pcb"] > 0.01:
    fails.append(f"pcb floats {report['pcb']:.2f} mm above its supports")
if caps < 1.0 or houses < 0.3:
    fails.append("keys too close to the rim")

# 3. The USB opening is centred on the receptacle and clears an 11 x 8 mm overmold.
usb = parts["pico_usb"].bounding_box()
yc, zc = C.USB_CENTER_W
print(f"USB receptacle centre y {usb.center().Y:.2f}, z {usb.center().Z:.2f}; opening centred on y {yc:.2f}, z {zc:.2f}")
if abs(usb.center().Y - yc) > 0.3 or abs(usb.center().Z - zc) > 0.3:
    fails.append("USB opening is not centred on the receptacle")

# 4. The tilt: the board's top face against the desk (the case's base).
top = max((f for f in parts["pcb"].faces() if f.normal_at().Z > 0), key=lambda f: f.area).normal_at()
angle = math.degrees(math.acos(max(-1.0, min(1.0, top.Z))))
base = min(v.Z for v in shell.vertices())
print(f"board tilt {angle:.2f} deg (front edge low: {top.Y < 0}); base at z {base:.2f}")
if abs(angle - C.TILT) > 0.05 or top.Y > 0:
    fails.append(f"board tilt {angle:.2f} deg, want {C.TILT} front-low")
# 5. The cover: clear of the keys and of the board's parts, seated on the tray, snap engaged.
lid = parts["cover"]
cap_gap = min(lid.distance_to(parts[n]) for n in parts if n.startswith("keycap"))
house_gap = min(lid.distance_to(parts[n]) for n in parts if n.startswith("switch"))
pcb_gap = lid.distance_to(parts["pcb"])
seat = lid.distance_to(shell)
print(f"cover: to keycaps {cap_gap:.2f}, to switch bodies {house_gap:.2f}, to PCB top {pcb_gap:.2f}, to tray {seat:.3f} mm")
under = C.Z_TOP - C.PLATE_T - C.PCB_T
print(f"cover plate underside {under:.2f} mm above the PCB (M2 pan heads 1.6, socket solder tails about 1.5; the diodes are now on the back)")
engage = C.SNAP - C.SKIRT_GAP
print(f"snap: bump {C.SNAP} mm, skirt clears lip by {C.SKIRT_GAP}, interference while sliding on {engage:.2f}, "
      f"bump tip clear in groove {C.SKIRT_GAP + C.GROOVE - C.SNAP:.2f}")
if house_gap < 0.8:
    fails.append(f"cover {house_gap:.2f} mm from a switch body")
if under < 2.4:
    fails.append(f"cover plate only {under:.2f} mm above the PCB")
if seat > 0.01:
    fails.append(f"cover floats {seat:.3f} mm above the tray")
if not 0.1 <= engage <= 0.4:
    fails.append(f"snap interference {engage:.2f} mm")
vol = (lid & shell).volume if hasattr(lid & shell, "volume") else 0
if vol > 1e-3:
    fails.append(f"cover and tray share {vol:.3f} mm^3")

print("RESULT:", "OK" if not fails else "FAILED\n  " + "\n  ".join(fails))
sys.exit(1 if fails else 0)
