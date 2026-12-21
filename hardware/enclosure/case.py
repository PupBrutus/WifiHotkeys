"""3D-printed tray case for the WifiHotkeys Pad PCB (hardware/WifiHotkeysPad.kicad_pcb).

Two printed halves, a clamshell, with no supports. The tray (`case`, printed floor-down): the
PCB drops in, rests on a ledge round the walls and on three standoffs, and is held by three M2
screws through its mounting holes (M2 x 8 self-tapping, or M2 heat-set inserts: see INSERT).
The cover (`cover`, printed top-down): a plate over the PCB with an opening per key, which
drops over the soldered switches (keycaps off) and snaps onto the tray's lip. Its top is 1 mm
below the MX switches' plate line, so it never touches a keycap.

The board sits at TILT degrees, front edge low, for a typing angle; the base is flat on the desk.

Board frame: x from the board's left (USB) edge, y from its front edge (the KiCad bottom edge,
where the slide switches are), z up from the PCB's underside; KiCad's local (X, Y) is (X, 41 - Y).
The world frame is the board frame turned TILT degrees about x, through the board's front
underside edge; the case's base lies on z = Z_BOT_W.

Check (each half): cad model dfm "$ID" --process printing --technology fdm --material petg
"""
import math

import build123d as bd
from cad import model

# ---- Board facts, from WifiHotkeysPad.kicad_pcb (checked by check_case.py) ----
PCB_W, PCB_D, PCB_T = 155.4, 41.0, 1.6
HOLES = [(58.65, 20.95), (96.75, 20.95), (134.85, 20.95)]       # M2 holes, board frame
SLIDES = [61.0, 73.0]                       # slide switch centres (x); actuators out of the front edge
PICO_Y = 41.0 - 28.575                      # Pico W centre line (y)
SOCKET_ROWS = [41.0 - 20.685, 41.0 - 38.465]
KEY_PITCH = 19.05

# ---- Assumed parts under the board (standard Pico W headers) ----
SOCKET_H = model.param("socket_height", 8.5, min=4, max=12, unit="mm")   # female header body
SPACER_H = model.param("header_spacer", 2.5, min=0, max=4, unit="mm")    # male header plastic on the Pico
PICO_T = 1.0
PICO_PARTS = 2.8                            # USB receptacle and RF can, below the (upside-down) Pico

# ---- Case parameters ----
GAP = model.param("board_gap", 0.5, min=0.2, max=1.5, unit="mm")        # board edge to wall, each side
WALL = model.param("wall", 2.4, min=1.6, max=4, unit="mm")
FLOOR = model.param("floor", 2.0, min=1.2, max=4, unit="mm")
RIM = model.param("rim_above_pcb", 4.0, min=0, max=4.8, unit="mm")      # MX plate line is 5 mm up
UNDER = model.param("clearance_under_pico", 2.5, min=1, max=6, unit="mm")
TILT = model.param("tilt", 5.0, min=0, max=10, unit="deg")             # board angle, front edge low
R0 = 1.0                                    # corner radius of the cavity; every outline is an offset of it
CORNER = R0 + WALL
LEDGE = 1.5                                 # shelf width (gap + 1 mm under the board)
LEDGE_DRAFT = 35                            # its underside 55 deg from the board: >= 45 deg once tilted
POST_D = 5.5
# Clamshell joint: the tray's walls stop at the PCB's top face; the inner part of the wall rises as
# a lip that the top cover's skirt slides over, and snap bumps on the lip click into a groove in it.
JOINT = PCB_T
LIP_T = 1.0                                 # lip thickness (inner part of the wall)
LIP_H = 2.5                                 # lip height above the joint
SKIRT_GAP = 0.15                            # lip to cover skirt, each side
SNAP = model.param("snap_bump", 0.35, min=0.1, max=0.6, unit="mm")     # bump height on the lip
GROOVE = SNAP + 0.05                        # groove depth in the skirt (0.2 mm clear at the bump's tip)
SNAP_Z = JOINT + 1.4                        # bump and groove centre, board frame
PLATE_T = 1.4                               # cover plate; its top at Z_TOP, 1 mm below the MX plate line
KEY_HOLE = model.param("key_opening", 16.2, min=15.8, max=17.0, unit="mm")  # passes an MX top housing (15.6)
INSERT = False                              # True: 3.2 mm holes for M2 heat-set inserts
PILOT_D = 3.2 if INSERT else 1.7
PILOT_DEPTH = 6.0 if INSERT else 10.0

PICO_BOTTOM = -(SOCKET_H + SPACER_H + PICO_T + PICO_PARTS)
X0, Y0 = -GAP - WALL, -GAP - WALL
OUT_W, OUT_D = PCB_W + 2 * (GAP + WALL), PCB_D + 2 * (GAP + WALL)
Z_TOP = PCB_T + RIM
DEEP = -45.0                                # board-frame solids run this far down, then are cut level

S, C = math.sin(math.radians(TILT)), math.cos(math.radians(TILT))


def to_world(y, z):
    return y * C - z * S, y * S + z * C


# The Pico's lowest corner sets the floor; the floor is level, so the gap grows toward the back.
PICO_LOW_W = to_world(PICO_Y - 10.5, PICO_BOTTOM)[1]
FLOOR_TOP_W = PICO_LOW_W - UNDER
Z_BOT_W = FLOOR_TOP_W - FLOOR
USB_Z = -(SOCKET_H + SPACER_H + PICO_T) - 1.4          # receptacle centre, board frame
USB_CENTER_W = to_world(PICO_Y, USB_Z)

MIN3 = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
CEN_MIN = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)


def box(x0, y0, z0, x1, y1, z1):
    return bd.Pos(x0, y0, z0) * bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN3)


def yz_prism(points, x0, x1):
    """A prism through x0..x1 of a polygon drawn in the (y, z) plane."""
    face = bd.Plane.YZ * bd.Polygon(*points, align=None)
    solid = bd.extrude(face, amount=(x1 - x0) / 2, both=True)
    return bd.Pos((x0 + x1) / 2, 0, 0) * solid


def rounded(offset, z0, z1):
    """The cavity's outline grown by offset, as a solid from z0 to z1 (board frame)."""
    solid = box(-GAP - offset, -GAP - offset, z0, PCB_W + GAP + offset, PCB_D + GAP + offset, z1)
    return bd.fillet(solid.edges().filter_by(bd.Axis.Z), R0 + offset)


def v_ring(inner, depth, zc, under=45):
    """A V-section band round the outline: depth deep at zc (from offset inner out to inner+depth),
    sloping back to the outline above at 45 degrees and below at `under` degrees from vertical.
    Includes everything inside."""
    w = PCB_W + 2 * (GAP + inner + depth)
    d = PCB_D + 2 * (GAP + inner + depth)
    face = bd.RectangleRounded(w, d, R0 + inner + depth)
    up = bd.extrude(bd.Plane.XY.offset(zc) * face, amount=depth, taper=45)
    below = depth / math.tan(math.radians(under))
    down = bd.extrude(bd.Plane(origin=(0, 0, zc), z_dir=(0, 0, -1)) * face, amount=below, taper=under)
    return bd.Pos(PCB_W / 2, PCB_D / 2, 0) * (up + down)


def tilt(shape):
    """Board frame to world frame."""
    return bd.Rot(TILT, 0, 0) * shape


def above(z):
    """The world above height z: a box far larger than the case."""
    return box(-100, -100, z, 300, 200, 100)


def case_body():
    shell = rounded(WALL, DEEP, JOINT) + rounded(LIP_T, JOINT - 0.1, JOINT + LIP_H)
    shell = tilt(shell) & above(Z_BOT_W)
    shell = bd.chamfer(shell.edges().group_by(bd.Axis.Z)[0], 0.6)     # elephant's-foot chamfer

    cavity = rounded(0, DEEP - 1, Z_TOP + 1)
    body = shell - (tilt(cavity) & above(FLOOR_TOP_W))

    # Snap bumps on the lip's outside: short lengths of a V-section band, a 45-degree lead-in on
    # top and a 55-degree underside (prints unsupported tilted, and holds the cover firmer).
    band = v_ring(LIP_T, SNAP, SNAP_Z, under=35) - rounded(LIP_T - 0.01, JOINT, JOINT + LIP_H + 1)
    spots = [box(x - 5, -20, JOINT, x + 5, 0, JOINT + LIP_H) for x in (25.0, 100.0, 135.0)]  # clear of the slots
    spots += [box(x - 5, PCB_D, JOINT, x + 5, PCB_D + 20, JOINT + LIP_H) for x in (25.0, 77.7, 130.0)]
    spots += [box(-20, PCB_D / 2 - 5, JOINT, 0, PCB_D / 2 + 5, JOINT + LIP_H),
              box(PCB_W, PCB_D / 2 - 5, JOINT, PCB_W + 20, PCB_D / 2 + 5, JOINT + LIP_H)]
    bumps = None
    for spot in spots:
        piece = band & spot
        bumps = piece if bumps is None else bumps + piece
    body += tilt(bumps)

    # Ledge under the board edge: full width at the board, none LEDGE / tan(55 deg) below it.
    lh = LEDGE / math.tan(math.radians(LEDGE_DRAFT))
    ring = box(-GAP, -GAP, -lh, PCB_W + GAP, PCB_D + GAP, 0)
    base = bd.Plane.XY.offset(-lh) * bd.Rectangle(PCB_W + 2 * GAP, PCB_D + 2 * GAP)
    taper = bd.Pos(PCB_W / 2, PCB_D / 2, 0) * bd.extrude(base, amount=lh, taper=LEDGE_DRAFT)
    ledge = ring - taper
    ledge -= box(SLIDES[0] - 6, -GAP - 0.1, -lh - 0.1, SLIDES[-1] + 7, 5, 0.1)  # slide switches
    # The Pico sockets start 1.1 mm in from the left edge and 1.27 mm from the front: keep the
    # ledge to 0.6 mm under the board there, so each socket body has 0.5 mm clear.
    ledge -= box(0.6, -GAP - 0.1, -lh - 0.1, 53.0, 23.5, 0.1)
    body += tilt(ledge)

    # Standoffs square to the board (so the screws are), down into the level floor.
    for x, y in HOLES:
        post = bd.Pos(x, y, DEEP) * bd.Cylinder(POST_D / 2, -DEEP, align=CEN_MIN)
        body += tilt(post) & above(FLOOR_TOP_W - 1)
        pilot = bd.Pos(x, y, -PILOT_DEPTH) * bd.Cylinder(PILOT_D / 2, PILOT_DEPTH + 0.1, align=CEN_MIN)
        body -= tilt(pilot)

    # USB opening in the left wall, drawn level (the plug goes in level): room for an 11 x 8 mm
    # overmold turned with the board, its top closed by 45-degree slopes to a 1 mm flat.
    yc, zc = USB_CENTER_W
    w, flat = 12.5, 1.0
    zr = zc + 4.6
    zb = max(FLOOR_TOP_W, zc - 4.8)
    pts = [(yc - w / 2, zb), (yc + w / 2, zb), (yc + w / 2, zr),
           (yc + flat / 2, zr + (w - flat) / 2), (yc - flat / 2, zr + (w - flat) / 2),
           (yc - w / 2, zr)]
    body -= yz_prism(pts, X0 - 1, -GAP + 0.1)

    # Slide-switch slots in the front wall: outside, a finger notch thins the wall to the lip's 1 mm; through
    # that, a 5 mm slot. The notch runs up to the joint, where the cover's skirt closes it over; the
    # slot runs on up through the lip, behind the skirt. Neither has a ceiling to print.
    for x in SLIDES:
        xc = x + 0.75                                   # actuator sits 0.75 mm off the body centre
        body -= tilt(box(xc - 4.5, Y0 - 1, -3.4, xc + 4.5, -GAP - LIP_T, JOINT))
        body -= tilt(box(xc - 2.5, Y0 - 1, -2.4, xc + 2.5, -GAP + 0.1, JOINT + LIP_H + 1))
    body.label = "case"
    body.color = "#3b3f46"
    return body


def cover_body():
    """The top half, in the board frame: a plate over the PCB with an opening per key, and a skirt
    that sits on the tray's wall at the joint and over its lip, with the snap groove inside."""
    outer = rounded(WALL, JOINT, Z_TOP)
    inner = rounded(LIP_T + SKIRT_GAP, JOINT - 1, Z_TOP - PLATE_T)
    cover = outer - inner - v_ring(LIP_T + SKIRT_GAP, GROOVE, SNAP_Z)
    for k in range(16):
        r, c = divmod(k, 8)
        cx, cy = 1.5 + 9.525 + KEY_PITCH * c, 41.0 - (1.0 + 9.525 + KEY_PITCH * r)
        hole = bd.Pos(cx, cy, Z_TOP - PLATE_T - 0.1) * bd.extrude(
            bd.RectangleRounded(KEY_HOLE, KEY_HOLE, 0.6), amount=PLATE_T + 0.2)
        cover -= hole
    cover.label = "cover"
    cover.color = "#3b3f46"
    return cover


def board_dummies():
    """The PCB and what hangs off it, as plain blocks, placed in the world frame: for fit checks
    and pictures only."""
    parts = []
    pcb = box(0, 0, 0, PCB_W, PCB_D, PCB_T)
    for x, y in HOLES:
        pcb -= bd.Pos(x, y, 0) * bd.Cylinder(1.1, PCB_T, align=CEN_MIN)
    pcb.label, pcb.color = "pcb", "#1f6f3f"
    parts.append(pcb)

    z_pico = -(SOCKET_H + SPACER_H)
    pico = box(1.0, PICO_Y - 10.5, z_pico - PICO_T, 52.0, PICO_Y + 10.5, z_pico)
    pico.label, pico.color = "pico_w", "#2e7d32"
    parts.append(pico)
    chips = box(5.5, PICO_Y - 9.0, PICO_BOTTOM, 51.0, PICO_Y + 9.0, z_pico - PICO_T)
    chips.label, chips.color = "pico_parts", "#9e9e9e"
    parts.append(chips)
    usb = box(-0.3, PICO_Y - 4.0, z_pico - PICO_T - 2.7, 5.0, PICO_Y + 4.0, z_pico - PICO_T)
    usb.label, usb.color = "pico_usb", "#c0c0c0"
    parts.append(usb)
    for i, y in enumerate(SOCKET_ROWS):
        s = box(1.1, y - 1.27, -SOCKET_H, 51.9, y + 1.27, 0)
        s.label, s.color = f"socket_{i + 1}", "#222222"
        h = box(1.1, y - 1.27, z_pico, 51.9, y + 1.27, -SOCKET_H)
        h.label, h.color = f"header_{i + 1}", "#333333"
        parts += [s, h]
    for i, x in enumerate(SLIDES):
        sw = box(x - 3.35, 0.55, -1.4, x + 3.35, 3.15, 0)
        sw.label, sw.color = f"slide_{i + 1}", "#b0b0b0"
        act = box(x + 0.1, -1.0, -1.1, x + 1.4, 0.55, -0.3)
        act.label, act.color = f"slide_{i + 1}_actuator", "#e0e0e0"
        parts += [sw, act]
    for k in range(16):                                 # SOD-123 diodes on the back, 1.15 mm tall
        r, c = divmod(k, 8)
        xb = 2.6 if c == 0 else 1.5 + KEY_PITCH * c
        yc = 41.0 - (1.0 + 9.525 + KEY_PITCH * r + 2.16)
        d = box(xb - 0.85, yc - 1.4, -1.15, xb + 0.85, yc + 1.4, 0)
        d.label, d.color = f"diode_{k + 1}", "#202020"
        parts.append(d)
    for k in range(16):
        r, c = divmod(k, 8)
        cx, cy = 1.5 + 9.525 + KEY_PITCH * c, 41.0 - (1.0 + 9.525 + KEY_PITCH * r)
        housing = box(cx - 7, cy - 7, PCB_T, cx + 7, cy + 7, PCB_T + 11.0)
        housing.label, housing.color = f"switch_{k + 1}", "#555555"
        cap = box(cx - 9, cy - 9, PCB_T + 11.0, cx + 9, cy + 9, PCB_T + 18.0)
        cap.label, cap.color = f"keycap_{k + 1}", "#d8d4c8"
        parts += [housing, cap]
    placed = []
    for p in parts:
        q = tilt(p)
        q.label, q.color = p.label, p.color
        placed.append(q)
    return placed


@model
def case():
    return case_body()


@model
def cover():
    """The top cover as it prints: upside down, its top face on the bed."""
    shape = bd.Pos(0, 0, Z_TOP) * (bd.Rot(180, 0, 0) * cover_body())
    shape.label, shape.color = "cover", "#3b3f46"
    return shape


@model
def case_assembly():
    lid = tilt(cover_body())
    lid.label, lid.color = "cover", "#4a4f58"
    return bd.Compound(children=[case().shape, lid, *board_dummies()], label="wifihotkeys_pad")


if __name__ == "__main__":
    case()
    cover()
    case_assembly()
