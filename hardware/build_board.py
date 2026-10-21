#!/usr/bin/env python
"""
Seattle Link Live Tracker - PCB generator.

Run with KiCad's bundled Python (it provides the `pcbnew` module):

    "C:/Program Files/KiCad/9.0/bin/python.exe" hardware/build_board.py

Writes hardware/kicad/seattle-link-tracker.kicad_pcb (zones filled) plus a netlist summary.
Everything geometric comes from link_layout.py so the board and the firmware's board_map.h agree.
"""
from __future__ import annotations

import json
import math
import os
import sys
import uuid

import pcbnew
from pcbnew import FromMM as mm, ToMM, VECTOR2I

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import link_layout as L  # noqa: E402
from geom import Obstacles, astar  # noqa: E402

OUT_DIR = os.path.join(HERE, "kicad")
PROJECT = "seattle-link-tracker"
FPDIR = os.environ.get("KICAD9_FOOTPRINT_DIR") or os.path.normpath(
    os.path.join(os.path.dirname(sys.executable), "..", "share", "kicad", "footprints"))

# ---- manufacturing rules (JLCPCB-friendly 2-layer) -----------------------------------------
CLR = 0.2            # copper clearance used by the router (board rule is 0.2)
W_DATA = 0.25        # data trace
W_STUB = 0.40        # short GND / decoupling stubs
W_PWR = 1.0
VIA_D, VIA_DRILL = 0.6, 0.3
EDGE_MARGIN = 0.8

# ---- LED cell geometry, expressed in the LED's flow frame (u = data flow, v = u rotated) -----
# SK6812MINI pads (native, rot 0): 1=DOUT(-1.75,-0.875) 2=VSS(-1.75,+0.875) 3=DIN(+1.75,+0.875) 4=VDD(+1.75,-0.875)
# In the flow frame (u along flow):  DIN(-0.875,-1.75)  VDD(+0.875,-1.75)  DOUT(+0.875,+1.75)  GND(-0.875,+1.75)
PAD_U, PAD_V = 0.875, 1.75
GND_VIA_V = 3.4       # GND via beyond the DOUT/GND pad column
CAP_V = -4.3          # decoupling cap centre, on the VDD/DIN side
CAP_VIA_V = -6.2


class Ctx:
    board: pcbnew.BOARD
    nets: dict
    obs: Obstacles
    stats: dict


C = Ctx()


def V(x: float, y: float) -> VECTOR2I:
    return VECTOR2I(mm(x), mm(y))


def comp_uuid(ref: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"seattle-link-tracker/{ref}"))


# ----------------------------------------------------------------------------------------------
# primitives
# ----------------------------------------------------------------------------------------------
def net(name: str):
    if not name:
        return None
    n = C.nets.get(name)
    if n is None:
        n = pcbnew.NETINFO_ITEM(C.board, name)
        C.board.Add(n)
        C.nets[name] = n
    return n


def layer_id(ly: str) -> int:
    return pcbnew.F_Cu if ly == "F" else pcbnew.B_Cu


def add_track(layer: str, pts, width: float, netname: str, register: bool = True) -> None:
    n = net(netname)
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        if abs(ax - bx) < 1e-9 and abs(ay - by) < 1e-9:
            continue
        t = pcbnew.PCB_TRACK(C.board)
        t.SetStart(V(ax, ay))
        t.SetEnd(V(bx, by))
        t.SetWidth(mm(width))
        t.SetLayer(layer_id(layer))
        t.SetNet(n)
        C.board.Add(t)
        if register:
            C.obs.add_seg(ax, ay, bx, by, width, netname, layer)
    C.stats["tracks"] = C.stats.get("tracks", 0) + max(0, len(pts) - 1)


def add_via(x: float, y: float, netname: str, dia: float = VIA_D, drill: float = VIA_DRILL) -> None:
    v = pcbnew.PCB_VIA(C.board)
    v.SetPosition(V(x, y))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    v.SetWidth(mm(dia))
    v.SetDrill(mm(drill))
    v.SetNet(net(netname))
    C.board.Add(v)
    C.obs.add_circle(x, y, dia / 2, netname, {"F", "B"})
    C.stats["vias"] = C.stats.get("vias", 0) + 1


def load_fp(lib: str, name: str, ref: str, value: str, x: float, y: float, rot: float = 0.0,
            show_ref: bool = False, strip_silk: bool = False):
    fp = pcbnew.FootprintLoad(os.path.join(FPDIR, lib + ".pretty"), name)
    if fp is None:
        raise RuntimeError(f"footprint not found: {lib}:{name}")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetReference(ref)
    fp.SetValue(value)
    fp.SetPosition(V(x, y))
    fp.SetOrientationDegrees(rot)
    fp.Reference().SetVisible(show_ref)
    fp.Value().SetVisible(False)
    if strip_silk:   # the map art provides its own silkscreen; library outlines of neighbouring LEDs would touch
        for it in fp.GraphicalItems():
            if it.GetLayer() == pcbnew.F_SilkS:
                it.SetLayer(pcbnew.F_Fab)
    try:
        fp.SetPath(pcbnew.KIID_PATH("/" + comp_uuid(ref)))
    except Exception:
        pass
    C.board.Add(fp)
    return fp


def pad_of(fp, num: str):
    p = fp.FindPadByNumber(num)
    if p is None:
        raise KeyError(f"{fp.GetReference()} has no pad {num}")
    return p


def pad_xy(fp, num: str) -> tuple[float, float]:
    p = pad_of(fp, num).GetPosition()
    return (ToMM(p.x), ToMM(p.y))


def set_pad_net(fp, num: str, netname: str) -> None:
    """Assign a net to every pad of footprint `fp` numbered `num` (some parts, e.g. tact switches, repeat numbers)."""
    n = net(netname)
    if n is None:
        return
    found = False
    for p in fp.Pads():
        if p.GetNumber() == num:
            p.SetNet(n)
            found = True
    if not found:
        raise KeyError(f"{fp.GetReference()} has no pad {num}")


def register_footprint_pads(fp) -> None:
    """Add every pad of fp to the obstacle database (net-tagged)."""
    for pad in fp.Pads():
        bb = pad.GetBoundingBox()
        x0, y0, x1, y1 = ToMM(bb.GetX()), ToMM(bb.GetY()), ToMM(bb.GetRight()), ToMM(bb.GetBottom())
        nm = pad.GetNetname()
        attr = pad.GetAttribute()
        if attr == pcbnew.PAD_ATTRIB_NPTH:
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            C.obs.add_circle(cx, cy, max(x1 - x0, y1 - y0) / 2 + 0.25, "", {"F", "B"})
        elif attr == pcbnew.PAD_ATTRIB_PTH:
            C.obs.add_rect(x0, y0, x1, y1, nm, {"F", "B"})
        else:
            C.obs.add_rect(x0, y0, x1, y1, nm, {"F"})


# ---- silkscreen / graphics ---------------------------------------------------------------------
def shape(kind: int, layer: int, a, b=None, w: float = 0.2, c=None, filled: bool = False):
    s = pcbnew.PCB_SHAPE(C.board)
    s.SetShape(kind)
    s.SetLayer(layer)
    s.SetWidth(mm(w))
    if kind == pcbnew.SHAPE_T_SEGMENT:
        s.SetStart(V(*a))
        s.SetEnd(V(*b))
    elif kind == pcbnew.SHAPE_T_CIRCLE:
        s.SetStart(V(*a))                       # centre
        s.SetEnd(V(a[0] + b, a[1]))             # radius
        s.SetFilled(filled)
    elif kind == pcbnew.SHAPE_T_ARC:
        s.SetArcGeometry(V(*a), V(*c), V(*b))   # start, mid, end
    C.board.Add(s)
    return s


def silk_line(a, b, w=0.2, layer=pcbnew.F_SilkS):
    return shape(pcbnew.SHAPE_T_SEGMENT, layer, a, b, w)


def silk_text(text: str, x: float, y: float, angle: float = 0.0, size: float = 1.5, thick: float = 0.2,
              just: str = "left", layer=pcbnew.F_SilkS, mirror: bool = False, bold: bool = False):
    t = pcbnew.PCB_TEXT(C.board)
    t.SetText(text)
    t.SetLayer(layer)
    t.SetPosition(V(x, y))
    t.SetTextSize(V(size, size))
    t.SetTextThickness(mm(thick))
    t.SetTextAngleDegrees(angle)
    t.SetHorizJustify({"left": pcbnew.GR_TEXT_H_ALIGN_LEFT, "right": pcbnew.GR_TEXT_H_ALIGN_RIGHT,
                       "center": pcbnew.GR_TEXT_H_ALIGN_CENTER}[just])
    t.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
    t.SetMirrored(mirror)
    t.SetBold(bold)
    C.board.Add(t)
    return t


# ----------------------------------------------------------------------------------------------
# frames
# ----------------------------------------------------------------------------------------------
class Frame:
    """Flow frame at a point: u = flow direction, v = u rotated 90deg counter-clockwise on screen (y down)."""

    def __init__(self, x: float, y: float, flow: tuple[float, float]):
        self.x, self.y = x, y
        self.u = flow
        self.v = (flow[1], -flow[0])
        # KiCad footprint rotation (CCW degrees) that maps the native flow (-y) onto `flow`
        self.rot = math.degrees(math.atan2(-flow[0], -flow[1])) % 360.0

    def P(self, a: float, b: float) -> tuple[float, float]:
        return (self.x + self.u[0] * a + self.v[0] * b, self.y + self.u[1] * a + self.v[1] * b)


# ----------------------------------------------------------------------------------------------
# LED cells
# ----------------------------------------------------------------------------------------------
def build_leds(lay: L.Layout) -> dict[int, dict]:
    """Place LEDs, decoupling caps, GND vias and the VDD stubs.  Returns per-LED info for chaining."""
    info: dict[int, dict] = {}
    for led in lay.leds:
        fr = Frame(led.x, led.y, led.flow)
        n = led.pos_in_string
        s = led.string
        last = n == len(lay.strings[s]) - 1
        din_net = f"S{s}_IN" if n == 0 else f"S{s}_{n}"
        dout_net = "" if last else f"S{s}_{n + 1}"

        fp = load_fp("LED_SMD", "LED_SK6812MINI_PLCC4_3.5x3.5mm_P1.75mm", led.ref, "SK6812MINI",
                     led.x, led.y, fr.rot, strip_silk=True)
        set_pad_net(fp, "1", dout_net)
        set_pad_net(fp, "2", "GND")
        set_pad_net(fp, "3", din_net)
        set_pad_net(fp, "4", "+5V")
        # --- verify the flow frame really matches the placed pads
        for num, (a, b) in {"3": (-PAD_U, -PAD_V), "4": (PAD_U, -PAD_V), "1": (PAD_U, PAD_V), "2": (-PAD_U, PAD_V)}.items():
            px, py = pad_xy(fp, num)
            ex, ey = fr.P(a, b)
            assert abs(px - ex) < 1e-3 and abs(py - ey) < 1e-3, (led.ref, num, (px, py), (ex, ey))
        register_footprint_pads(fp)
        # pin-1 (DOUT) orientation dot, just beyond the DOUT pad
        shape(pcbnew.SHAPE_T_CIRCLE, pcbnew.F_SilkS, fr.P(PAD_U, 3.1), 0.22, 0.2, filled=True)

        cref = f"C{led.idx + 1}"
        cx, cy = fr.P(PAD_U, CAP_V)
        cap = load_fp("Capacitor_SMD", "C_0603_1608Metric", cref, "100nF", cx, cy, fr.rot, strip_silk=True)
        set_pad_net(cap, "1", "+5V")
        set_pad_net(cap, "2", "GND")
        register_footprint_pads(cap)
        # check cap pad 1 is the inner one
        c1 = pad_xy(cap, "1")
        e1 = fr.P(PAD_U, CAP_V + 0.775)
        assert abs(c1[0] - e1[0]) < 1e-3 and abs(c1[1] - e1[1]) < 1e-3, (cref, c1, e1)

        vdd = fr.P(PAD_U, -PAD_V)
        add_track("F", [vdd, c1], 0.5, "+5V")                       # VDD pad -> cap pad 1
        gpad = fr.P(-PAD_U, PAD_V)
        gvia = fr.P(-PAD_U, GND_VIA_V)
        add_track("F", [gpad, gvia], W_STUB, "GND")
        add_via(*gvia, "GND")
        cg = pad_xy(cap, "2")
        cvia = fr.P(PAD_U, CAP_VIA_V)
        add_track("F", [cg, cvia], W_STUB, "GND")
        add_via(*cvia, "GND")

        info[led.idx] = dict(fr=fr, fp=fp, din=fr.P(-PAD_U, -PAD_V), dout=fr.P(PAD_U, PAD_V),
                             din_net=din_net, dout_net=dout_net, last=last)
    return info


def chain_links(lay: L.Layout, info: dict[int, dict]) -> None:
    """DOUT of every LED to DIN of the next LED in its string."""
    for st in lay.strings:
        for a, b in zip(st, st[1:]):
            ia, ib = info[a.idx], info[b.idx]
            A, B = ia["dout"], ib["din"]
            netname = ia["dout_net"]
            fa, fb = ia["fr"], ib["fr"]
            same_frame = abs(fa.u[0] - fb.u[0]) < 1e-9 and abs(fa.u[1] - fb.u[1]) < 1e-9
            pts = None
            if same_frame:
                du = (B[0] - A[0]) * fa.u[0] + (B[1] - A[1]) * fa.u[1]
                dv = (B[0] - A[0]) * fa.v[0] + (B[1] - A[1]) * fa.v[1]
                if du > 1.4 and abs(dv + 2 * PAD_V) < 1e-6:
                    m1 = (A[0] + fa.u[0] * du / 2, A[1] + fa.u[1] * du / 2)
                    m2 = (m1[0] + fa.v[0] * dv, m1[1] + fa.v[1] * dv)
                    cand = [A, m1, m2, B]
                    if C.obs.polyline_clear(cand, W_DATA, netname, "F", CLR - 0.01):
                        pts = cand
            if pts is None:
                w = (min(A[0], B[0]) - 6, min(A[1], B[1]) - 6, max(A[0], B[0]) + 6, max(A[1], B[1]) + 6)
                pts = astar(C.obs, A, B, netname, "F", W_DATA, CLR, w, res=0.1, free_radius=0.9)
                if pts is None:
                    raise RuntimeError(f"could not route data link {a.ref}->{b.ref}")
                C.stats["astar_links"] = C.stats.get("astar_links", 0) + 1
            add_track("F", pts, W_DATA, netname)


def route(layer, a, b, netname, width=W_DATA, margin=6.0, res=0.1, free_radius=0.9, window=None):
    """Maze-route a net from a to b on one layer and add the copper."""
    w = window or (min(a[0], b[0]) - margin, min(a[1], b[1]) - margin,
                   max(a[0], b[0]) + margin, max(a[1], b[1]) + margin)
    pts = astar(C.obs, a, b, netname, layer, width, CLR, w, res=res, free_radius=free_radius)
    if pts is None:
        raise RuntimeError(f"no route for {netname} {a}->{b} on {layer}")
    add_track(layer, pts, width, netname)
    return pts


# ----------------------------------------------------------------------------------------------
# board outline, mounting holes, zones
# ----------------------------------------------------------------------------------------------
def board_outline(x0, y0, x1, y1, r=4.0):
    ed = pcbnew.Edge_Cuts
    shape(pcbnew.SHAPE_T_SEGMENT, ed, (x0 + r, y0), (x1 - r, y0), 0.1)
    shape(pcbnew.SHAPE_T_SEGMENT, ed, (x1, y0 + r), (x1, y1 - r), 0.1)
    shape(pcbnew.SHAPE_T_SEGMENT, ed, (x1 - r, y1), (x0 + r, y1), 0.1)
    shape(pcbnew.SHAPE_T_SEGMENT, ed, (x0, y1 - r), (x0, y0 + r), 0.1)
    k = r * (1 - math.sqrt(0.5))
    shape(pcbnew.SHAPE_T_ARC, ed, (x0, y0 + r), (x0 + r, y0), 0.1, c=(x0 + k, y0 + k))
    shape(pcbnew.SHAPE_T_ARC, ed, (x1 - r, y0), (x1, y0 + r), 0.1, c=(x1 - k, y0 + k))
    shape(pcbnew.SHAPE_T_ARC, ed, (x1, y1 - r), (x1 - r, y1), 0.1, c=(x1 - k, y1 - k))
    shape(pcbnew.SHAPE_T_ARC, ed, (x0 + r, y1), (x0, y1 - r), 0.1, c=(x0 + k, y1 - k))


def add_zone(layer: str, netname: str, rect, priority: int = 0):
    z = pcbnew.ZONE(C.board)
    z.SetLayer(layer_id(layer))
    z.SetNet(net(netname))
    ol = z.Outline()
    ol.NewOutline()
    x0, y0, x1, y1 = rect
    for px, py in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        ol.Append(mm(px), mm(py))
    z.SetMinThickness(mm(0.25))
    z.SetLocalClearance(mm(CLR))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(mm(0.3))
    z.SetThermalReliefSpokeWidth(mm(0.4))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    z.SetAssignedPriority(priority)
    C.board.Add(z)
    return z


# ----------------------------------------------------------------------------------------------
# silkscreen map art
# ----------------------------------------------------------------------------------------------
def draw_map_art(lay: L.Layout) -> None:
    # track lines
    for a, b in lay.segments:
        silk_line(L.POS[a], L.POS[b], 0.8)
    # station rings + labels
    for sid, st in L.STATIONS.items():
        x, y = L.POS[sid]
        shape(pcbnew.SHAPE_T_CIRCLE, pcbnew.F_SilkS, (x, y), 3.0, 0.25)
        lx, ly, ang, just = L.label_spec(sid)
        silk_text(st.name, lx, ly, ang, size=1.5, thick=0.22, just=just)


def wrap(text: str, width: float, size: float) -> list[str]:
    per = 0.80 * size            # measured average advance of KiCad's stroke font
    maxc = max(8, int(width / per))
    out, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > maxc:
            out.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        out.append(cur)
    return out


def draw_titles(x_left: float, y_top: float, width: float) -> None:
    y = y_top
    silk_text("SEATTLE LINK", x_left, y, 0, size=3.6, thick=0.5, just="left")
    y += 5.4
    silk_text("LIVE TRACKER", x_left, y, 0, size=3.6, thick=0.5, just="left")
    y += 5.6
    paras = [
        (1.5, 0.2, "1 Line   Lynnwood - Federal Way"),
        (1.5, 0.2, "2 Line   Lynnwood - Redmond"),
        (1.3, 0.17, "Each station has one LED. Between stations two more LEDs light as a train glides past."),
        (1.3, 0.17, "A green dot is a 1 Line train, a blue dot a 2 Line train. The fading tail trails BEHIND the train: the bright head points where it is going."),
        (1.3, 0.17, "Lynnwood to Int'l District/Chinatown is shared by both lines."),
        (1.1, 0.15, "Seattle Link Live Tracker - Rev A - open hardware"),
    ]
    for size, thick, text in paras:
        for line in wrap(text, width, size):
            silk_text(line, x_left, y, 0, size=size, thick=thick, just="left")
            y += size * 1.6
        y += 1.6
