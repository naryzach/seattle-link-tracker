#!/usr/bin/env python
"""
Generate the Seattle Link Live Tracker PCB - ALL-SMD Variant.

Runs under KiCad's bundled Python:
    "C:/Program Files/KiCad/9.0/bin/python.exe" hardware_all_smd/generate_pcb_smd.py
"""
from __future__ import annotations

import json
import math
import os
import sys

import pcbnew
from pcbnew import FromMM as mm, VECTOR2I

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT_HW = os.path.normpath(os.path.join(HERE, "..", "hardware"))
sys.path.insert(0, PARENT_HW)

import build_board as B
import link_layout as L
from geom import Obstacles, astar

# Override paths in build_board for the All-SMD project
B.OUT_DIR = os.path.join(HERE, "kicad")
B.PROJECT = "seattle-link-tracker-all-smd"

PCB_PATH = os.path.join(B.OUT_DIR, B.PROJECT + ".kicad_pcb")
PRO_PATH = os.path.join(B.OUT_DIR, B.PROJECT + ".kicad_pro")

XIAO_PIN_NAMES = {1: "D0", 2: "D1", 3: "D2", 4: "D3", 5: "D4", 6: "D5", 7: "D6",
                  8: "D7", 9: "D8", 10: "D9", 11: "D10", 12: "3V3", 13: "GND", 14: "5V"}


def make_xiao_smd(ref: str, x: float, y: float):
    """Seeed XIAO ESP32-S3 module with castellated SMD pads on top copper."""
    fp = pcbnew.FOOTPRINT(B.C.board)
    fp.SetFPID(pcbnew.LIB_ID("seattle-link-tracker", "XIAO_SMD_2x7_P2.54mm"))
    fp.SetReference(ref)
    fp.SetValue("XIAO ESP32-S3")
    fp.SetAttributes(2)  # 2 = FP_SMD so KiCad exports it to the SMD position/CPL file
    fp.Reference().SetVisible(False)
    fp.Value().SetVisible(False)
    names = XIAO_PIN_NAMES
    for n in range(1, 15):
        px = 7.62 - 2.54 * (n - 1) if n <= 7 else -7.62 + 2.54 * (n - 8)
        py = -7.62 if n <= 7 else 7.62
        p = pcbnew.PAD(fp)
        p.SetNumber(str(n))
        p.SetShape(pcbnew.PAD_SHAPE_RECT)
        p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        # 1.6mm wide, 2.4mm tall pad extending outward for easy hand soldering or reflow
        p.SetSize(VECTOR2I(mm(1.6), mm(2.4)))
        p.SetLayerSet(p.SMDMask())
        p.SetPosition(B.V(px, py + (-0.3 if n <= 7 else 0.3)))
        p.SetPinFunction(names[n])
        fp.Add(p)

    def fl(a, b, w=0.15):
        s = pcbnew.PCB_SHAPE(fp)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.F_SilkS)
        s.SetStart(B.V(*a))
        s.SetEnd(B.V(*b))
        s.SetWidth(mm(w))
        fp.Add(s)

    for a, b in [((-10.4, -8.9), (10.55, -8.9)), ((10.55, -8.9), (10.55, 8.9)), ((10.55, 8.9), (-10.4, 8.9)),
                 ((-10.4, 8.9), (-10.4, -8.9)), ((10.55, -4.5), (12.05, -4.5)), ((12.05, -4.5), (12.05, 4.5)),
                 ((12.05, 4.5), (10.55, 4.5))]:
        fl(a, b)
    t = pcbnew.PCB_TEXT(fp)
    t.SetText("XIAO (SMD)")
    t.SetLayer(pcbnew.F_SilkS)
    t.SetPosition(B.V(-1.0, 0.0))
    t.SetTextSize(B.V(1.3, 1.3))
    t.SetTextThickness(mm(0.18))
    fp.Add(t)
    fp.SetPosition(B.V(x, y))
    fp.SetPath(pcbnew.KIID_PATH("/" + B.comp_uuid(ref)))
    B.C.board.Add(fp)
    return fp


def gnd_via_near(fp, padnum, netname="GND", rmin=1.3, rmax=3.4):
    pt = B.pad_xy(fp, padnum)
    steps = int((rmax - rmin) / 0.3) + 1
    for i in range(steps):
        rr = rmin + 0.3 * i
        for k in range(16):
            a = 2 * math.pi * k / 16
            vx, vy = pt[0] + rr * math.cos(a), pt[1] + rr * math.sin(a)
            if not B.C.obs.point_clear(vx, vy, B.VIA_D / 2, netname, ("F", "B"), B.CLR):
                continue
            tr = [pt, (vx, vy)]
            if B.C.obs.polyline_clear(tr, B.W_STUB, netname, "F", B.CLR - 0.01):
                B.add_track("F", tr, B.W_STUB, netname)
                B.add_via(vx, vy, netname)
                return (vx, vy)
    # If no immediate via spot, search wider radius
    for rr in (4.0, 5.0, 6.0):
        for k in range(24):
            a = 2 * math.pi * k / 24
            vx, vy = pt[0] + rr * math.cos(a), pt[1] + rr * math.sin(a)
            if B.C.obs.point_clear(vx, vy, B.VIA_D / 2, netname, ("F", "B"), B.CLR):
                tr = [pt, (vx, vy)]
                if B.C.obs.polyline_clear(tr, B.W_STUB, netname, "F", B.CLR - 0.01):
                    B.add_track("F", tr, B.W_STUB, netname)
                    B.add_via(vx, vy, netname)
                    return (vx, vy)
    raise RuntimeError(f"no GND via spot near {fp.GetReference()}.{padnum}")


def find_via_near(pt, netname, rmin=1.6, rmax=5.0, prefer=None):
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
        if not B.C.obs.point_clear(vx, vy, B.VIA_D / 2, netname, ("F", "B"), B.CLR):
            continue
        w = (min(pt[0], vx) - 4, min(pt[1], vy) - 4, max(pt[0], vx) + 4, max(pt[1], vy) + 4)
        stub = astar(B.C.obs, pt, (vx, vy), netname, "F", B.W_DATA, B.CLR, w, res=0.1, free_radius=0.9)
        if stub:
            return (vx, vy), stub
    return None


def build_mcu_smd(lay: L.Layout, info: dict) -> dict:
    xb = L.board_bounds()[2]
    XC, YC = xb - 12.3, 150.0
    out: dict = {}

    # ---- XIAO SMD socket -----------------------------------------------------------------------
    u1 = make_xiao_smd("U1", XC, YC)
    for num, nn in {"1": "MCU_D0", "2": "MCU_D1", "3": "MCU_D2", "9": "BTN", "10": "SDA", "11": "SCL",
                    "12": "+3V3", "13": "GND", "14": "+5V_MCU"}.items():
        B.set_pad_net(u1, num, nn)
    B.register_footprint_pads(u1)
    gnd_via_near(u1, "13", rmin=1.8, rmax=4.5)

    # ---- three driver modules -----------------------------------------------------------------
    pin_to_string = {pin: s for s, pin in enumerate(L.STRING_PINS)}
    drive_vias = {}
    my = 126.0
    for k, mx in enumerate((xb - 6.5, xb - 16.5, xb - 26.5)):
        s = pin_to_string[f"D{k}"]
        n = k + 1
        u = B.load_fp("Package_TO_SOT_SMD", "SOT-23-5", f"U{1 + n}", "74AHCT1G125", mx, my, 90)
        px = {i: B.pad_xy(u, str(i)) for i in range(1, 6)}
        B.set_pad_net(u, "1", "GND")
        B.set_pad_net(u, "2", f"S{s}_A")
        B.set_pad_net(u, "3", "GND")
        B.set_pad_net(u, "4", f"S{s}_DRV")
        B.set_pad_net(u, "5", "+5V")
        B.register_footprint_pads(u)
        rin = B.load_fp("Resistor_SMD", "R_0603_1608Metric", f"R{n}", "1k", mx, my + 3.6, 90)
        B.set_pad_net(rin, "1", f"MCU_D{k}")
        B.set_pad_net(rin, "2", f"S{s}_A")
        B.register_footprint_pads(rin)
        rpd = B.load_fp("Resistor_SMD", "R_0603_1608Metric", f"R{n + 3}", "10k", mx + 2.4, my + 3.6, 90)
        B.set_pad_net(rpd, "1", "GND")
        B.set_pad_net(rpd, "2", f"S{s}_A")
        B.register_footprint_pads(rpd)
        rout = B.load_fp("Resistor_SMD", "R_0603_1608Metric", f"R{n + 6}", "330", mx + 0.95, my - 3.6, 90)
        B.set_pad_net(rout, "1", f"S{s}_DRV")
        B.set_pad_net(rout, "2", f"S{s}_IN")
        B.register_footprint_pads(rout)
        cb = B.load_fp("Capacitor_SMD", "C_0603_1608Metric", f"C{200 + n}", "100nF", mx - 3.2, my - 1.1375, 0)
        B.set_pad_net(cb, "1", "GND")
        B.set_pad_net(cb, "2", "+5V")
        B.register_footprint_pads(cb)
        B.add_track("F", [B.pad_xy(rin, "2"), px[2]], B.W_DATA, f"S{s}_A")
        B.add_track("F", [B.pad_xy(rin, "2"), B.pad_xy(rpd, "2")], B.W_DATA, f"S{s}_A")
        B.add_track("F", [px[4], B.pad_xy(rout, "1")], B.W_DATA, f"S{s}_DRV")
        B.add_track("F", [B.pad_xy(cb, "2"), px[5]], B.W_STUB, "+5V")
        gnd_via_near(u, "1")
        gnd_via_near(u, "3")
        gnd_via_near(rpd, "1")
        gnd_via_near(cb, "1")
        vp = B.pad_xy(rout, "2")
        vv = (vp[0], vp[1] - 1.9)
        B.add_track("F", [vp, vv], B.W_DATA, f"S{s}_IN")
        B.add_via(*vv, f"S{s}_IN")
        drive_vias[s] = vv
        B.route("F", B.pad_xy(u1, str(k + 1)), B.pad_xy(rin, "1"), f"MCU_D{k}", margin=6)
    out["drive_vias"] = drive_vias

    # ---- power entry (ALL SMD) -------------------------------------------------------------
    # SMD DC Barrel Jack (PJ-036AH-SMT, rotated 270 so opening faces right edge)
    j1 = B.load_fp("Connector_BarrelJack", "BarrelJack_CUI_PJ-036AH-SMT_Horizontal", "J1", "DC 5V 3A SMD", xb - 12.0, 92.0, 270, show_ref=True)
    B.set_pad_net(j1, "1", "VIN")
    B.set_pad_net(j1, "2", "GND")
    B.set_pad_net(j1, "3", "GND")
    B.register_footprint_pads(j1)
    gnd_via_near(j1, "2", rmin=1.8, rmax=4.5)
    gnd_via_near(j1, "3", rmin=1.8, rmax=4.5)

    f1 = B.load_fp("Fuse", "Fuse_1812_4532Metric", "F1", "PTC 3A hold", xb - 4.0, 108.0, 90, show_ref=True)
    B.set_pad_net(f1, "2", "VIN")
    B.set_pad_net(f1, "1", "VFUSED")
    B.register_footprint_pads(f1)
    B.route("F", B.pad_xy(j1, "1"), B.pad_xy(f1, "2"), "VIN", width=1.5, margin=5)

    q1 = B.load_fp("Package_TO_SOT_SMD", "SOT-23", "Q1", "AO3401A", xb - 4.0, 116.0, 0, show_ref=True)
    B.set_pad_net(q1, "1", "GND")
    B.set_pad_net(q1, "2", "+5V")
    B.set_pad_net(q1, "3", "VFUSED")
    B.pad_of(q1, "2").SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
    B.register_footprint_pads(q1)
    B.route("F", B.pad_xy(f1, "1"), B.pad_xy(q1, "3"), "VFUSED", width=1.0, margin=5)
    gnd_via_near(q1, "1")

    # SMD 1000uF 10V Bulk Capacitor (C_Elec_8x10.2)
    cb1 = B.load_fp("Capacitor_SMD", "C_Elec_8x10.2", "CB1", "1000uF 10V SMD", xb - 20.0, 108.0, 0, show_ref=True)
    B.set_pad_net(cb1, "1", "+5V")
    B.set_pad_net(cb1, "2", "GND")
    B.register_footprint_pads(cb1)
    B.route("F", B.pad_xy(q1, "2"), B.pad_xy(cb1, "1"), "+5V", width=0.8, margin=8)
    gnd_via_near(cb1, "2", rmin=2.0, rmax=4.5)

    # XIAO supply diode
    d1 = B.load_fp("Diode_SMD", "D_SMA", "D1", "SS14", XC + 10.3, YC + 7.62 + 7.0, -90, show_ref=False)
    B.set_pad_net(d1, "1", "+5V_MCU")
    B.set_pad_net(d1, "2", "+5V")
    B.register_footprint_pads(d1)
    B.route("F", B.pad_xy(u1, "14"), B.pad_xy(d1, "1"), "+5V_MCU", width=0.8, margin=4)

    # SMD MODE button (PTS645 / TS-1187A)
    sw1 = B.load_fp("Button_Switch_SMD", "SW_SPST_PTS645Sx43SMTR92", "SW1", "MODE", XC - 22.0, YC + 12.0, 0, show_ref=True)
    B.set_pad_net(sw1, "1", "BTN")
    B.set_pad_net(sw1, "2", "GND")
    B.register_footprint_pads(sw1)
    # Tie opposing pads of each pin across the switch body
    B.add_track("F", [(XC - 22.0 - 3.98, YC + 12.0 - 2.25), (XC - 22.0 + 3.98, YC + 12.0 - 2.25)], B.W_DATA, "BTN")
    B.add_track("F", [(XC - 22.0 - 3.98, YC + 12.0 + 2.25), (XC - 22.0 + 3.98, YC + 12.0 + 2.25)], B.W_STUB, "GND")
    B.route("F", B.pad_xy(u1, "9"), B.pad_xy(sw1, "1"), "BTN", width=0.4, margin=8)
    gnd_via_near(sw1, "2", rmin=2.0, rmax=4.5)

    # silkscreen annotations
    S_ = B.silk_text
    S_("DC IN 5V 3A (SMD, center +)", xb - 42.0, 84.0, 0, size=1.3, thick=0.18, just="left")
    S_("USB-C: program / serial", XC - 13.0, YC - 12.5, 0, size=1.1, thick=0.15, just="left")
    for k, mx in enumerate((xb - 6.5, xb - 16.5, xb - 26.5)):
        S_(f"D{k}>" + L.STRING_NAMES[pin_to_string[f'D{k}']], mx - 6.5, my - 9.0, 0, size=1.0, thick=0.14, just="left")
    S_("MODE button (SMD)", XC - 28.5, YC + 19.5, 0, size=1.0, thick=0.14, just="left")
    return out


def feed_strings(lay, info, mcu) -> None:
    for s in sorted(mcu["drive_vias"]):
        netname = f"S{s}_IN"
        first = lay.strings[s][0]
        din = info[first.idx]["din"]
        found = find_via_near(din, netname, rmin=1.5, rmax=8.0)
        if not found:
            raise RuntimeError(f"no feed via spot near string {s} DIN {din}")
        (vx, vy), stub = found
        B.add_track("F", stub, B.W_DATA, netname)
        B.add_via(vx, vy, netname)
        B.route("B", mcu["drive_vias"][s], (vx, vy), netname, res=0.4, margin=12, free_radius=0.6)


def add_power_straps() -> int:
    C = B.C
    n = 0
    for x in [48.0]:
        top, bot = (x, -7.5), (x, 9.0)
        ok = all(C.obs.point_clear(px, py, 0.9, "+5V", ("F", "B"), B.CLR) for px, py in (top, bot))
        if ok and C.obs.polyline_clear([top, bot], 2.0, "+5V", "B", B.CLR):
            B.add_via(*top, "+5V", dia=1.0, drill=0.5)
            B.add_via(*bot, "+5V", dia=1.0, drill=0.5)
            B.add_track("B", [top, bot], 2.0, "+5V")
            n += 1
    return n


def write_project() -> None:
    pro = {
        "board": {
            "design_settings": {
                "defaults": {
                    "board_outline_line_width": 0.1, "copper_line_width": 0.2, "copper_text_size_h": 1.5,
                    "copper_text_size_v": 1.5, "copper_text_thickness": 0.3, "silk_line_width": 0.15,
                    "silk_text_size_h": 1.0, "silk_text_size_v": 1.0, "silk_text_thickness": 0.15,
                    "other_line_width": 0.1, "fab_line_width": 0.1,
                    "pads": {"drill": 1.0, "height": 1.7, "width": 1.7},
                },
                "rules": {
                    "min_clearance": 0.2, "min_connection": 0.2, "min_copper_edge_clearance": 0.5,
                    "min_hole_clearance": 0.25, "min_hole_to_hole": 0.25, "min_microvia_diameter": 0.2,
                    "min_microvia_drill": 0.1, "min_silk_clearance": 0.0, "min_text_height": 0.8,
                    "min_text_thickness": 0.08, "min_through_hole_diameter": 0.3, "min_track_width": 0.2,
                    "min_via_annular_width": 0.1, "min_via_diameter": 0.5, "solder_mask_to_copper_clearance": 0.0,
                    "use_height_for_length_calcs": True,
                },
                "rule_severities": {
                    "lib_footprint_issues": "ignore", "lib_footprint_mismatch": "ignore",
                    "silk_over_copper": "ignore", "silk_overlap": "ignore", "silk_edge_clearance": "warning",
                    "via_dangling": "warning", "track_dangling": "warning",
                },
            },
        },
        "meta": {"filename": B.PROJECT + ".kicad_pro", "version": 3},
        "net_settings": {
            "classes": [
                {"name": "Default", "clearance": 0.2, "track_width": 0.25, "via_diameter": 0.6, "via_drill": 0.3,
                 "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
                 "microvia_diameter": 0.3, "microvia_drill": 0.1, "wire_width": 6, "bus_width": 12,
                 "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)",
                 "priority": 2147483647},
                {"name": "Power", "clearance": 0.2, "track_width": 1.0, "via_diameter": 0.8, "via_drill": 0.4,
                 "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
                 "microvia_diameter": 0.3, "microvia_drill": 0.1, "wire_width": 6, "bus_width": 12,
                 "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)",
                 "priority": 0},
            ],
            "meta": {"version": 3},
            "net_colors": None,
            "netclass_assignments": None,
            "netclass_patterns": [
                {"netclass": "Power", "pattern": "+5V"}, {"netclass": "Power", "pattern": "GND"},
                {"netclass": "Power", "pattern": "VIN"}, {"netclass": "Power", "pattern": "+5V_MCU"},
            ],
        },
    }
    with open(PRO_PATH, "w", encoding="utf8") as f:
        json.dump(pro, f, indent=2)


def write_lib_tables() -> None:
    libs = ["LED_SMD", "Capacitor_SMD", "Resistor_SMD", "Package_TO_SOT_SMD", "Connector_BarrelJack", "Fuse",
            "Diode_SMD", "Button_Switch_SMD", "MountingHole"]
    rows = "".join(
        '  (lib (name "%s")(type "KiCad")(uri "${KICAD9_FOOTPRINT_DIR}/%s.pretty")(options "")(descr ""))\n' % (n, n)
        for n in libs)
    rows += '  (lib (name "seattle-link-tracker")(type "KiCad")(uri "${KIPRJMOD}/seattle-link-tracker.pretty")(options "")(descr "Project footprints"))\n'
    with open(os.path.join(B.OUT_DIR, "fp-lib-table"), "w", encoding="utf8") as f:
        f.write("(fp_lib_table\n  (version 7)\n" + rows + ")\n")


def name_unconnected_pads() -> int:
    led_pins = {"1": "DOUT", "2": "VSS", "3": "DIN", "4": "VDD"}
    n = 0
    for fp in B.C.board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH or pad.GetNetname():
                continue
            num = pad.GetNumber()
            if ref.startswith("LED"):
                pin = led_pins[num]
            elif ref == "U1":
                pin = XIAO_PIN_NAMES.get(int(num), "~") if num.isdigit() else "~"
            else:
                pin = "~"
            nm = f"unconnected-({ref}-Pad{num})" if pin == "~" else f"unconnected-({ref}-{pin}-Pad{num})"
            pad.SetNet(B.net(nm))
            n += 1
    return n


def main() -> None:
    os.makedirs(B.OUT_DIR, exist_ok=True)
    C = B.C
    C.board = pcbnew.BOARD()
    C.nets = {}
    C.obs = Obstacles()
    C.stats = {}
    B.net("GND")
    B.net("+5V")

    lay = L.build_layout()
    x0, y0, x1, y1 = L.board_bounds()
    B.board_outline(x0, y0, x1, y1)
    info = B.build_leds(lay)
    B.chain_links(lay, info)
    mcu = build_mcu_smd(lay, info)
    feed_strings(lay, info, mcu)
    add_power_straps()
    B.draw_map_art(lay)
    B.draw_titles(72.0, -164.0, 36.0)
    holes = ((-37.0, -166.0), (107.0, -166.0), (-37.0, 166.0), (60.0, 166.0), (-37.0, 6.0), (107.0, 40.0))
    for i, (hx, hy) in enumerate(holes, start=1):
        h = B.load_fp("MountingHole", "MountingHole_3.2mm_M3", f"H{i}", "M3", hx, hy, 0)
        B.register_footprint_pads(h)

    name_unconnected_pads()

    # zones: +5V on top, GND underneath
    inset = B.EDGE_MARGIN
    rect = (x0 + inset, y0 + inset, x1 - inset, y1 - inset)
    B.add_zone("F", "+5V", rect, priority=1)
    B.add_zone("B", "GND", rect, priority=1)

    C.board.Save(PCB_PATH)
    b2 = pcbnew.LoadBoard(PCB_PATH)
    pcbnew.ZONE_FILLER(b2).Fill(b2.Zones())
    pcbnew.SaveBoard(PCB_PATH, b2)
    write_project()
    write_lib_tables()
    print("PCB successfully generated:", PCB_PATH)


if __name__ == "__main__":
    main()
