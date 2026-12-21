"""Layout properties DRC does not check. Run: cad run layout_checks.py"""
import math
import sys
from collections import defaultdict
from cad import kicad_pcb, kicad_sch

board = kicad_pcb.read("WifiHotkeysPad.kicad_pcb")
sch = kicad_sch.read("WifiHotkeysPad.kicad_sch")

# 0. Board against schematic, pin by pin.
want = {(p.ref, p.number): p.net for p in sch.pins if not p.ref.startswith("#")}
have = {(p.part, p.number): p.net for p in board.pads if p.number}
diff = [(k, want.get(k), have.get(k)) for k in sorted(set(want) | set(have)) if want.get(k) != have.get(k)]
print(f"{len(diff)} pin(s) differ from the schematic", diff[:8])

# 1. Octolinear segments.
off = []
for t in board.tracks:
    if t.arc:
        continue
    for (x0, y0), (x1, y1) in zip(t.points, t.points[1:]):
        a = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 45
        if min(a, 45 - a) > 0.5:
            off.append((t.net, t.layer, (round(x0, 2), round(y0, 2))))
print(f"{len(off)} segment(s) off 45-degree steps", off[:5])

# 2. Detours on two-pad nets; per-net length and via count for the rest.
length, vias = defaultdict(float), defaultdict(int)
for t in board.tracks:
    length[t.net] += sum(math.dist(a, b) for a, b in zip(t.points, t.points[1:]))
for v in board.vias:
    vias[v.net] += 1
for net in board.nets:
    if len(net.pads) == 2 and length[net.name]:
        r = length[net.name] / max(math.dist(net.pads[0].at, net.pads[1].at), 1e-6)
        if r > 1.6:
            print(f"detour: {net.name} is {r:.1f}x its straight line")
for n in sorted(length):
    if n.startswith(("/ROW", "/COL", "/WIFI", "/USB")):
        print(f"  {n}: {length[n]:.1f} mm, {vias[n]} via(s)")

# 3. Narrowest track per class (signals carry microamps; 0.25 mm is ample).
print("narrowest track:", min(t.width for t in board.tracks), "mm;", len(board.vias), "vias total")

# 4. Against JLCPCB's standard 2-layer service (limits from its capabilities page, as tabulated in the
#    pcb skill's manufacturing reference, read 2026-11-04): ring 0.18 min, drill 0.15 min,
#    track/space 0.10, copper to edge 0.2, silkscreen text 1.0 mm high / 0.15 mm stroke.
JLC = dict(ring=0.18, drill=0.15, track=0.10, silk_h=1.0, silk_w=0.15)
rings = [(v.diameter - v.drill) / 2 for v in board.vias]
print(f"vias: {len(board.vias)}, sizes {sorted({(v.diameter, v.drill) for v in board.vias})}, "
      f"thinnest ring {min(rings):.3f} mm (JLCPCB min {JLC['ring']})")
pad_rings = []
for p in board.pads:
    if p.drill and p.number and p.polygon:
        xs = [q[0] for q in p.polygon]; ys = [q[1] for q in p.polygon]
        pad_rings.append(((min(max(xs) - min(xs), max(ys) - min(ys)) - p.drill) / 2, p.part, p.number))
print("thinnest plated pad ring %.3f mm at %s.%s" % min(pad_rings))
print("smallest non-plated hole %.2f mm (JLCPCB min %.2f)" % (min(h.diameter for h in board.holes), JLC["drill"]))
silk = [t for t in board.texts if "Silk" in (t.layer or "")]
def height(t):
    return t.size if isinstance(t.size, (int, float)) else min(t.size)
small = [(t.text, t.layer, t.size) for t in silk if height(t) < JLC["silk_h"] - 1e-6]
print(f"silkscreen texts: {len(silk)}; under {JLC['silk_h']} mm high: {small[:6]}")
edge = board.outline
print("narrowest track %.2f mm (JLCPCB min %.2f)" % (min(t.width for t in board.tracks), JLC["track"]))

# Exit status: fail on anything that would block ordering (detours are only reported).
problems = []
if diff:
    problems.append(f"{len(diff)} pin(s) differ from the schematic")
if off:
    problems.append(f"{len(off)} segment(s) off 45-degree steps")
if min(rings) < JLC["ring"]:
    problems.append(f"via ring {min(rings):.3f} mm under {JLC['ring']}")
if min(pad_rings)[0] < JLC["ring"]:
    problems.append("plated pad ring %.3f mm at %s.%s" % min(pad_rings))
if small:
    problems.append(f"{len(small)} silkscreen text(s) under {JLC['silk_h']} mm")
if min(t.width for t in board.tracks) < JLC["track"]:
    problems.append("track narrower than %.2f mm" % JLC["track"])
print("RESULT:", "OK" if not problems else "FAILED\n  " + "\n  ".join(problems))
sys.exit(1 if problems else 0)
