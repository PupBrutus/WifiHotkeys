"""Step 3 of the board: GND pours on both layers, kept off the Pico W's antenna end.

Run with: cad run pour_board.py   (creates each zone only if it is not there yet)
"""
from cad import kicad_pcb
from kicode.board_types import BoardLayer, Zone, ZoneConnectionStyle, ZoneType
from kicode.geometry import PolygonWithHoles, PolyLine, PolyLineNode, Vector2
from kicode.util.units import from_mm

BOARD = "WifiHotkeysPad.kicad_pcb"
OX, OY, W, H = 50.0, 50.0, 155.4, 41.0
# The Pico's far end (opposite USB) is at local x = 52.0; its antenna sits there. Keep pours off
# a region from 8 mm inside that end to 6 mm beyond it, across the Pico's width and to the edge.
ANTENNA = (44.0, 16.5, 58.0, H)


def outline(x0, y0, x1, y1):
    line = PolyLine()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        line.nodes.append(PolyLineNode.from_point(Vector2.from_xy_mm(OX + x, OY + y)))
    line.closed = True
    poly = PolygonWithHoles()
    poly.outline = line
    return poly


with kicad_pcb.edit(BOARD) as b:
    names = {z.name for z in b.get_zones()}
    gnd = next(n for n in b.get_nets() if n.name == "GND")
    new = []
    for layer, name in ((BoardLayer.BL_F_Cu, "GND_top"), (BoardLayer.BL_B_Cu, "GND_bottom")):
        if name in names:
            continue
        z = Zone()
        z.type = ZoneType.ZT_COPPER
        z.name = name
        z.layers = [layer]
        z.net = gnd
        z.outline = outline(0, 0, W, H)
        z.clearance = from_mm(0.3)
        z.min_thickness = from_mm(0.25)
        new.append(z)
    if "Pico_W_antenna" not in names:
        k = Zone()
        k.type = ZoneType.ZT_RULE_AREA
        k.name = "Pico_W_antenna"
        k.layers = [BoardLayer.BL_F_Cu, BoardLayer.BL_B_Cu]
        k.outline = outline(*ANTENNA)
        s = k.rule_area_settings
        s.keepout_copper = True        # no pour; tracks, vias and pads stay allowed
        s.keepout_tracks = False
        s.keepout_vias = False
        s.keepout_pads = False
        s.keepout_footprints = False
        new.append(k)
    if new:
        b.create_items(new)
    # Pads join the pours solid: at 2.54 mm pitch with tracks between, thermal spokes starve.
    zones = [z for z in b.get_zones() if z.name in ("GND_top", "GND_bottom")]
    for z in zones:
        z.connection.zone_connection = ZoneConnectionStyle.ZCS_FULL
    b.update_items(zones)
    b.refill_zones()
