"""Step 4 of the board: silkscreen labels on the back and the Pico W's outline on B.Fab.

Run with: cad run label_board.py   (adds each text only if the board does not hold it yet)
"""
from cad import kicad_pcb
from kicode.board_types import BoardLayer, BoardRectangle, BoardText
from kicode.geometry import Vector2
from kicode.util.units import from_mm

BOARD = "WifiHotkeysPad.kicad_pcb"
OX, OY = 50.0, 50.0
PICO = (1.0, 18.075, 52.0, 39.075)      # Pico W body: 51 x 21 mm, USB end 1 mm in from the left edge

TEXTS = [  # (text, local x, local y, size mm, layer)
    ("WifiHotkeys Pad rev A", 117.0, 36.4, 1.2, BoardLayer.BL_B_SilkS),
    ("Pico W on this side: chips face away, USB at left edge", 117.0, 38.7, 1.0, BoardLayer.BL_B_SilkS),
    ("SW17 WIFI_DIS", 61.0, 35.6, 1.0, BoardLayer.BL_B_SilkS),
    ("SW18 USB_DIS", 73.0, 35.6, 1.0, BoardLayer.BL_B_SilkS),
    ("Pico W (USB end)", 8.0, 29.0, 1.0, BoardLayer.BL_B_Fab),
]

with kicad_pcb.edit(BOARD) as b:
    have = {t.value for t in b.get_text() if isinstance(t, BoardText)}
    new = []
    for value, x, y, size, layer in TEXTS:
        if value in have:
            continue
        t = BoardText()
        t.value = value
        t.layer = layer
        t.position = Vector2.from_xy_mm(OX + x, OY + y)
        a = t.attributes
        a.size = Vector2.from_xy_mm(size, size)
        a.stroke_width = from_mm(0.15)
        a.mirrored = True                     # back-side text reads correctly from the back
        new.append(t)
    fab = [s for s in b.get_shapes() if s.layer == BoardLayer.BL_B_Fab and isinstance(s, BoardRectangle)]
    if not fab:
        r = BoardRectangle()
        r.top_left = Vector2.from_xy_mm(OX + PICO[0], OY + PICO[1])
        r.bottom_right = Vector2.from_xy_mm(OX + PICO[2], OY + PICO[3])
        r.layer = BoardLayer.BL_B_Fab
        r.attributes.stroke.width = from_mm(0.1)
        new.append(r)
    if new:
        b.create_items(new)
    # The slide switches' own reference fields sit where their labels go; the labels name them.
    sw = [fp for fp in b.get_footprints() if fp.reference_field.text.value in ("SW17", "SW18")]
    for fp in sw:
        fp.reference_field.visible = False
    b.update_items(sw)
