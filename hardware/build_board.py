"""Step 1 of the board: outline, rules, parts from the schematic's netlist, and placement.

Run with: cad run build_board.py   (sets absolute positions; safe to run again)

Board frame used below (mm, y down): board corner at (OX, OY); key (row r, col c) centred at
  x = 1.5 + 9.525 + 19.05*c,  y = 1.0 + 9.525 + 19.05*r.
The Pico W sockets go on the back. Their pin rows sit 17.78 mm apart: row A in the gap between
the two key rows, row B in the strip below row 2, so no socket pin is under a switch housing.
"""
from cad import kicad_pcb, kicad_sch
from kicode.board_types import BoardLayer, BoardRectangle
from kicode.geometry import Angle, Vector2
from kicode.util.units import from_mm

BOARD = "WifiHotkeysPad.kicad_pcb"
OX, OY = 50.0, 50.0
W, H = 155.4, 41.0
M, T, P = 1.5, 1.0, 19.05             # left margin, top margin, key pitch
ROW_A, ROW_B = 20.685, 38.465         # socket pin rows (board-local y)
PICO_PIN1_X = 2.37                    # Pico end 1 mm in from the left edge; pin 1 is 1.37 mm from its end


def key_centre(k):
    r, c = divmod(k - 1, 8)
    return M + 9.525 + P * c, T + 9.525 + P * r


def at(x, y):
    return Vector2.from_xy_mm(OX + x, OY + y)


# Placement: reference -> (local x, local y, degrees, side)
place = {}
for k in range(1, 17):
    cx, cy = key_centre(k)
    place[f"SW{k}"] = (cx + 2.54, cy - 5.08, 0, "F")        # MX footprint origin is pin 1
    xb = cx - 9.525 if (k - 1) % 8 else 2.6                 # diode in the gap left of its key
    # SOD-123 on the back, in the gap left of its key: cathode (pad 1) on the row track at cy + 3.81,
    # anode 3.3 mm above it. All SMD parts on one side, for a single-sided assembly order.
    place[f"D{k}"] = (xb, cy + 3.81 - 1.65, 90, "B")
place["J1"] = (PICO_PIN1_X, ROW_A, 270, "B")                # Pico pins 1..20 run +x from the USB end
place["J2"] = (PICO_PIN1_X, ROW_B, 270, "B")                # Pico pins 40..21
place["SW17"] = (61.0, H - 2.15, 180, "B")                  # actuator out over the bottom edge
place["SW18"] = (73.0, H - 2.15, 180, "B")
for i, xb in enumerate((M + 3 * P, M + 5 * P, M + 7 * P), start=1):
    place[f"H{i}"] = (xb, T + 2 * 9.525, 0, "F")            # between the key rows, at column gaps

# Rules (JSON, outside the edit; checked against JLCPCB's standard 2-layer service):
# 0.2 mm clearance, 0.25 mm signal tracks, 0.5 mm ground, 0.7/0.3 mm vias (0.2 mm ring; JLCPCB's
# minimum is 0.18), 0.3 mm copper to edge.
import json
pro = json.load(open("WifiHotkeysPad.kicad_pro"))
r = pro["board"]["design_settings"]["rules"]
r.update(min_clearance=0.2, min_track_width=0.2, min_via_diameter=0.6, min_via_annular_width=0.18, min_through_hole_diameter=0.3,
         min_copper_edge_clearance=0.3, min_hole_clearance=0.25)
classes = pro["net_settings"]["classes"]
default = next(c for c in classes if c["name"] == "Default")
default.update(track_width=0.25, clearance=0.2, via_diameter=0.7, via_drill=0.3)
if not any(c["name"] == "Ground" for c in classes):
    classes.append(dict(default, name="Ground", track_width=0.5, priority=0))
pro["net_settings"]["netclass_patterns"] = [{"netclass": "Ground", "pattern": "GND"}]
json.dump(pro, open("WifiHotkeysPad.kicad_pro", "w"), indent=2)

(netlist,) = kicad_sch.export("WifiHotkeysPad.kicad_sch", "netlist", "tmp").written

with kicad_pcb.edit(BOARD) as b:
    # Outline.
    if not [s for s in b.get_shapes() if s.layer == BoardLayer.BL_Edge_Cuts]:
        edge = BoardRectangle()
        edge.top_left, edge.bottom_right = at(0, 0), at(W, H)
        edge.layer = BoardLayer.BL_Edge_Cuts
        edge.attributes.stroke.width = from_mm(0.1)
        b.create_items([edge])

    print(b.import_netlist(str(netlist)).report)

    fps = {fp.reference_field.text.value: fp for fp in b.get_footprints()}
    to_flip = [fps[r] for r, (_, _, _, side) in place.items()
               if side == "B" and fps[r].layer != BoardLayer.BL_B_Cu]
    if to_flip:
        b.flip_items(to_flip)
        fps = {fp.reference_field.text.value: fp for fp in b.get_footprints()}
    for ref, (x, y, deg, _) in place.items():
        fp = fps[ref]
        fp.position = at(x, y)
        fp.orientation = Angle.from_degrees(deg)
    b.update_items(list(fps.values()))

    # Reference fields: diodes and sockets have no room on silk (identified on Fab and by the
    # board texts); each key's number goes inside its switch outline, below the centre hole.
    fps = {fp.reference_field.text.value: fp for fp in b.get_footprints()}
    for ref, fp in fps.items():
        if ref[0] in "DJ":
            fp.reference_field.visible = False
        elif ref.startswith("SW") and int(ref[2:]) <= 16:
            cx, cy = key_centre(int(ref[2:]))
            fp.reference_field.text.position = at(cx, cy + 4.6)
    b.update_items(list(fps.values()))
