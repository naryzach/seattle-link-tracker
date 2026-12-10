"""
Controller block of the Seattle Link tracker board: XIAO socket, three 3.3V->5V data drivers,
power entry, button and I2C header.  Uses the helpers in build_board.py.
"""
from __future__ import annotations

import math

import pcbnew
from pcbnew import FromMM as mm, VECTOR2I

import build_board as B
import link_layout as L
from build_board import V, C, add_track, add_via, load_fp, pad_of, pad_xy, set_pad_net, register_footprint_pads, route
from geom import astar


XIAO_PIN_NAMES = {1: "D0", 2: "D1", 3: "D2", 4: "D3", 5: "D4", 6: "D5", 7: "D6",
                  8: "D7", 9: "D8", 10: "D9", 11: "D10", 12: "3V3", 13: "GND", 14: "5V"}


# ----------------------------------------------------------------------------------------------
def make_xiao(ref: str, x: float, y: float):
    """Seeed XIAO (ESP32-S3 / C3 / C6 ...) socket: two rows of 7 through-hole pads, 15.24 mm apart, USB toward +x."""
    fp = pcbnew.FOOTPRINT(C.board)
    fp.SetFPID(pcbnew.LIB_ID("seattle-link-tracker", "XIAO_Socket_2x7_P2.54mm"))
    fp.SetReference(ref)
    fp.SetValue("XIAO ESP32-S3")
    fp.Reference().SetVisible(False)
    fp.Value().SetVisible(False)
    names = XIAO_PIN_NAMES
    for n in range(1, 15):
        px = 7.62 - 2.54 * (n - 1) if n <= 7 else -7.62 + 2.54 * (n - 8)
        py = -7.62 if n <= 7 else 7.62
        p = pcbnew.PAD(fp)
        p.SetNumber(str(n))
        p.SetShape(pcbnew.PAD_SHAPE_RECT if n == 1 else pcbnew.PAD_SHAPE_CIRCLE)
        p.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        p.SetSize(VECTOR2I(mm(1.7), mm(1.7)))
        p.SetDrillSize(VECTOR2I(mm(1.0), mm(1.0)))
        p.SetLayerSet(p.PTHMask())
        p.SetPosition(V(px, py))
        p.SetPinFunction(names[n])
        fp.Add(p)

    def fl(a, b, w=0.15):
        s = pcbnew.PCB_SHAPE(fp)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.F_SilkS)
        s.SetStart(V(*a))
        s.SetEnd(V(*b))
        s.SetWidth(mm(w))
        fp.Add(s)

    for a, b in [((-10.4, -8.9), (10.55, -8.9)), ((10.55, -8.9), (10.55, 8.9)), ((10.55, 8.9), (-10.4, 8.9)),
                 ((-10.4, 8.9), (-10.4, -8.9)), ((10.55, -4.5), (12.05, -4.5)), ((12.05, -4.5), (12.05, 4.5)),
                 ((12.05, 4.5), (10.55, 4.5))]:
        fl(a, b)
    t = pcbnew.PCB_TEXT(fp)
    t.SetText("XIAO")
    t.SetLayer(pcbnew.F_SilkS)
    t.SetPosition(V(-1.0, 0.0))
    t.SetTextSize(V(1.4, 1.4))
    t.SetTextThickness(mm(0.18))
    fp.Add(t)
    fp.SetPosition(V(x, y))
    fp.SetPath(pcbnew.KIID_PATH("/" + B.comp_uuid(ref)))
    C.board.Add(fp)
    return fp


def gnd_via_near(fp, padnum, netname="GND", rmin=1.3, rmax=3.4):
    pt = pad_xy(fp, padnum)
    steps = int((rmax - rmin) / 0.3) + 1
    for i in range(steps):
        rr = rmin + 0.3 * i
        for k in range(16):
            a = 2 * math.pi * k / 16
            vx, vy = pt[0] + rr * math.cos(a), pt[1] + rr * math.sin(a)
            if not C.obs.point_clear(vx, vy, B.VIA_D / 2, netname, ("F", "B"), B.CLR):
                continue
            tr = [pt, (vx, vy)]
            if C.obs.polyline_clear(tr, B.W_STUB, netname, "F", B.CLR - 0.01):
                add_track("F", tr, B.W_STUB, netname)
                add_via(vx, vy, netname)
                return (vx, vy)
    raise RuntimeError(f"no GND via spot near {fp.GetReference()}.{padnum}")


def find_via_near(pt, netname, rmin=1.6, rmax=5.0, prefer=None):
    """Spot for a via plus an F.Cu stub back to `pt`; returns (via_xy, stub_pts) or None."""
    cands = []
    r = rmin
    while r <= rmax + 1e-9:
        for k in range(24):
            a = 2 * math.pi * k / 24
            cands.append((r + (0.0 if prefer is None else 0.3 * prefer(pt[0] + r * math.cos(a), pt[1] + r * math.sin(a))),
                          pt[0] + r * math.cos(a), pt[1] + r * math.sin(a)))
        r += 0.4
    cands.sort(key=lambda c: c[0])
    for _, vx, vy in cands:
        if not C.obs.point_clear(vx, vy, B.VIA_D / 2, netname, ("F", "B"), B.CLR):
            continue
        w = (min(pt[0], vx) - 4, min(pt[1], vy) - 4, max(pt[0], vx) + 4, max(pt[1], vy) + 4)
        stub = astar(C.obs, pt, (vx, vy), netname, "F", B.W_DATA, B.CLR, w, res=0.1, free_radius=0.9)
        if stub:
            return (vx, vy), stub
    return None


# ----------------------------------------------------------------------------------------------
def build_mcu(lay: L.Layout, info: dict) -> dict:
    xb = L.board_bounds()[2]
    XC, YC = xb - 12.3, 150.0
    out: dict = {}

    # ---- XIAO socket ---------------------------------------------------------------------------
    u1 = make_xiao("U1", XC, YC)
    for num, nn in {"1": "MCU_D0", "2": "MCU_D1", "3": "MCU_D2", "9": "BTN", "10": "SDA", "11": "SCL",
                    "12": "+3V3", "13": "GND", "14": "+5V_MCU"}.items():
        set_pad_net(u1, num, nn)
    register_footprint_pads(u1)

    # ---- three driver modules: XIAO Dk -> 1k -> 74AHCT1G125 -> 330R -> string input --------------
    pin_to_string = {pin: s for s, pin in enumerate(L.STRING_PINS)}
    drive_vias = {}
    my = 126.0
    for k, mx in enumerate((xb - 6.5, xb - 16.5, xb - 26.5)):
        s = pin_to_string[f"D{k}"]
        n = k + 1
        u = load_fp("Package_TO_SOT_SMD", "SOT-23-5", f"U{1 + n}", "74AHCT1G125", mx, my, 90)
        px = {i: pad_xy(u, str(i)) for i in range(1, 6)}
        assert px[2][1] > my > px[4][1], "SOT-23-5 orientation unexpected"
        set_pad_net(u, "1", "GND")
        set_pad_net(u, "2", f"S{s}_A")
        set_pad_net(u, "3", "GND")
        set_pad_net(u, "4", f"S{s}_DRV")
        set_pad_net(u, "5", "+5V")
        register_footprint_pads(u)
        rin = load_fp("Resistor_SMD", "R_0603_1608Metric", f"R{n}", "1k", mx, my + 3.6, 90)
        set_pad_net(rin, "1", f"MCU_D{k}")
        set_pad_net(rin, "2", f"S{s}_A")
        register_footprint_pads(rin)
        rpd = load_fp("Resistor_SMD", "R_0603_1608Metric", f"R{n + 3}", "10k", mx + 2.4, my + 3.6, 90)
        set_pad_net(rpd, "1", "GND")
        set_pad_net(rpd, "2", f"S{s}_A")
        register_footprint_pads(rpd)
        rout = load_fp("Resistor_SMD", "R_0603_1608Metric", f"R{n + 6}", "330", mx + 0.95, my - 3.6, 90)
        set_pad_net(rout, "1", f"S{s}_DRV")
        set_pad_net(rout, "2", f"S{s}_IN")
        register_footprint_pads(rout)
        cb = load_fp("Capacitor_SMD", "C_0603_1608Metric", f"C{200 + n}", "100nF", mx - 3.2, my - 1.1375, 0)
        set_pad_net(cb, "1", "GND")
        set_pad_net(cb, "2", "+5V")
        register_footprint_pads(cb)
        add_track("F", [pad_xy(rin, "2"), px[2]], B.W_DATA, f"S{s}_A")
        add_track("F", [pad_xy(rin, "2"), pad_xy(rpd, "2")], B.W_DATA, f"S{s}_A")
        add_track("F", [px[4], pad_xy(rout, "1")], B.W_DATA, f"S{s}_DRV")
        add_track("F", [pad_xy(cb, "2"), px[5]], B.W_STUB, "+5V")
        gnd_via_near(u, "1")
        gnd_via_near(u, "3")
        gnd_via_near(rpd, "1")
        gnd_via_near(cb, "1")
        vp = pad_xy(rout, "2")
        vv = (vp[0], vp[1] - 1.9)
        add_track("F", [vp, vv], B.W_DATA, f"S{s}_IN")
        add_via(*vv, f"S{s}_IN")
        drive_vias[s] = vv
        route("F", pad_xy(u1, str(k + 1)), pad_xy(rin, "1"), f"MCU_D{k}", margin=6)
    out["drive_vias"] = drive_vias

    # ---- power entry ---------------------------------------------------------------------------
    j1 = load_fp("Connector_BarrelJack", "BarrelJack_Horizontal", "J1", "DC 5V 3A", xb - 2.5, 92.0, 0, show_ref=True)
    set_pad_net(j1, "1", "VIN")
    set_pad_net(j1, "2", "GND")
    register_footprint_pads(j1)
    f1 = load_fp("Fuse", "Fuse_1812_4532Metric", "F1", "PTC 3A hold", xb - 4.0, 108.0, 90, show_ref=True)
    set_pad_net(f1, "2", "VIN")
    set_pad_net(f1, "1", "VFUSED")
    register_footprint_pads(f1)
    add_track("F", [pad_xy(j1, "1"), (xb - 2.5, 100.0), pad_xy(f1, "2")], 1.5, "VIN")
    # reverse-polarity protection: P-MOSFET in the supply path (gate to GND, body diode blocks a reversed supply)
    q1 = load_fp("Package_TO_SOT_SMD", "SOT-23", "Q1", "AO3401A", xb - 4.0, 116.0, 0, show_ref=True)
    set_pad_net(q1, "1", "GND")
    set_pad_net(q1, "2", "+5V")
    set_pad_net(q1, "3", "VFUSED")
    pad_of(q1, "2").SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)   # carry the full load current into the pour
    register_footprint_pads(q1)
    route("F", pad_xy(f1, "1"), pad_xy(q1, "3"), "VFUSED", width=1.0, margin=5)
    gnd_via_near(q1, "1")
    cb1 = load_fp("Capacitor_THT", "CP_Radial_D8.0mm_P3.50mm", "CB1", "1000uF 10V", xb - 20.0, 108.0, 0, show_ref=True)
    set_pad_net(cb1, "1", "+5V")
    set_pad_net(cb1, "2", "GND")
    register_footprint_pads(cb1)
    route("F", pad_xy(q1, "2"), pad_xy(cb1, "1"), "+5V", width=0.8, margin=8)

    # ---- XIAO supply diode, button, I2C header -------------------------------------------------
    d1 = load_fp("Diode_SMD", "D_SMA", "D1", "SS14", XC + 10.3, YC + 7.62 + 7.0, -90, show_ref=False)
    set_pad_net(d1, "1", "+5V_MCU")
    set_pad_net(d1, "2", "+5V")
    register_footprint_pads(d1)
    route("F", pad_xy(u1, "14"), pad_xy(d1, "1"), "+5V_MCU", width=0.8, margin=4)
    sw1 = load_fp("Button_Switch_THT", "SW_PUSH_6mm", "SW1", "MODE", XC - 22.0, YC + 12.0, 0, show_ref=True)
    set_pad_net(sw1, "1", "BTN")
    set_pad_net(sw1, "2", "GND")
    register_footprint_pads(sw1)
    j2 = load_fp("Connector_PinSocket_2.54mm", "PinSocket_1x04_P2.54mm_Vertical", "J2", "I2C", XC - 2.54, YC + 12.0, 90,
                 show_ref=True)
    for num, nn in {"1": "SDA", "2": "SCL", "3": "+3V3", "4": "GND"}.items():
        set_pad_net(j2, num, nn)
    register_footprint_pads(j2)
    for a, b_, nn in [("10", "1", "SDA"), ("11", "2", "SCL"), ("12", "3", "+3V3")]:
        route("F", pad_xy(u1, a), pad_xy(j2, b_), nn, width=0.4)
    route("F", pad_xy(u1, "9"), pad_xy(sw1, "1"), "BTN", width=0.4, margin=8)

    # ---- silkscreen annotations for the controller area ----------------------------------------
    S = B.silk_text
    S("DC IN 5V 3A  (center +)", xb - 36.0, 84.0, 0, size=1.3, thick=0.18, just="left")
    S("USB-C: program / serial", XC - 13.0, YC - 12.5, 0, size=1.1, thick=0.15, just="left")
    for k, mx in enumerate((xb - 6.5, xb - 16.5, xb - 26.5)):
        S(f"D{k}>" + L.STRING_NAMES[pin_to_string[f'D{k}']], mx - 6.5, my - 9.0, 0, size=1.0, thick=0.14, just="left")
    S("SDA SCL 3V3 GND", XC - 5.0, YC + 17.0, 0, size=1.0, thick=0.14, just="left")
    S("MODE button", XC - 28.5, YC + 19.5, 0, size=1.0, thick=0.14, just="left")
    return out
