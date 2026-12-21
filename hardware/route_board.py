"""Step 2 of the board: routing, by cad's router following this plan (no autorouter).

Run with: cad run route_board.py STEP      (STEP = diodes | rows | cols | modes | gnd)
Each step routes only what it names; connections already joined get no copper, so a step
can run again harmlessly. Layer convention: COL nets mostly F.Cu (vertical), ROW nets B.Cu
(horizontal), boot-mode lines wherever they fit.
"""
import sys

from cad import kicad_pcb
from cad.kicad import route

BOARD = "WifiHotkeysPad.kicad_pcb"
step = sys.argv[1]

if step == "diodes":            # each switch's pin 2 to its diode's anode: short, back side (SMD diodes), no vias
    plan = [{"net": f"Net-(D{k}-A)", "layers": ["B.Cu"], "vias": 0}
            for k in range(1, 17)]
    opts = dict(layers={"B.Cu": 1})
elif step == "rows":            # cathodes along each key row on the back, then to the Pico
    plan = ["/ROW1", "/ROW3", "/ROW2", "/ROW4"]
    opts = dict(layers={"B.Cu": 1, "F.Cu": 3}, via_cost=4)
elif step == "cols":            # pin 1 of the two keys in each column, and their twin 4 columns on
    plan = ["/COL1", "/COL2", "/COL3", "/COL4"]
    opts = dict(layers={"F.Cu": 1, "B.Cu": 2}, via_cost=4)
elif step == "modes":
    plan = ["/WIFI_DIS", "/USB_DIS"]
    opts = dict(layers={"F.Cu": 1, "B.Cu": 1}, via_cost=3)
elif step == "gnd":              # only the GND pins inside the antenna keep-out, which no pour reaches
    plan = [("J1.18", "J1.13"), ("J2.18", "J2.13")]
    opts = dict(layers={"B.Cu": 1, "F.Cu": 1}, via_cost=3)
else:
    raise SystemExit(f"unknown step {step}")

with kicad_pcb.edit(BOARD) as b:
    routed = route(b, plan, **opts)
    b.refill_zones()
print("\n".join(routed.human_lines()))
