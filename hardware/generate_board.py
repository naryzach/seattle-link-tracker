#!/usr/bin/env python
"""
Generate the Seattle Link Live Tracker PCB.

    "C:/Program Files/KiCad/9.0/bin/python.exe" hardware/generate_board.py

Output: hardware/kicad/seattle-link-tracker.kicad_pcb (zones filled) + .kicad_pro
"""
from __future__ import annotations

import json
import os
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_board as B  # noqa: E402
import board_mcu  # noqa: E402
import link_layout as L  # noqa: E402
from geom import Obstacles  # noqa: E402

PCB_PATH = os.path.join(B.OUT_DIR, B.PROJECT + ".kicad_pcb")
PRO_PATH = os.path.join(B.OUT_DIR, B.PROJECT + ".kicad_pro")


def feed_strings(lay, info, mcu) -> None:
    """Connect each driver output (via) to its string's first DIN pad with a long run on the bottom copper."""
    for s in sorted(mcu["drive_vias"]):
        netname = f"S{s}_IN"
        first = lay.strings[s][0]
        din = info[first.idx]["din"]
        found = board_mcu.find_via_near(din, netname, rmin=1.5, rmax=8.0)
        if not found:
            raise RuntimeError(f"no feed via spot near string {s} DIN {din}")
        (vx, vy), stub = found
        B.add_track("F", stub, B.W_DATA, netname)
        B.add_via(vx, vy, netname)
        B.route("B", mcu["drive_vias"][s], (vx, vy), netname, res=0.4, margin=12, free_radius=0.6)
        print(f"  string {s} ({L.STRING_NAMES[s]}): feed via at ({vx:.2f},{vy:.2f})")


def add_power_straps() -> int:
    """5V straps on the bottom copper tie the top-side 5V pours on both sides of the east arm together."""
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
        else:
            print("  WARNING: strap at x=%.1f blocked" % x)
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


def xiao_footprint_text() -> str:
    """The custom XIAO socket footprint as a .kicad_mod (also embedded in the board)."""
    import uuid as _uuid

    def u(*p):
        return str(_uuid.uuid5(_uuid.NAMESPACE_URL, "seattle-link-tracker/fp/" + "/".join(map(str, p))))

    names = board_mcu.XIAO_PIN_NAMES
    out = ['(footprint "XIAO_Socket_2x7_P2.54mm"', "\t(version 20241229)", '\t(generator "pcbnew")',
           '\t(generator_version "9.0")', '\t(layer "F.Cu")',
           '\t(descr "Seeed Studio XIAO module (ESP32-S3/C3/C6, RP2040, ...): two rows of 7 pins, 2.54 mm pitch, rows 15.24 mm apart; USB-C toward +X")',
           '\t(tags "XIAO seeed esp32 socket")']
    for name, val, y, layer in (("Reference", "REF**", -11.0, "F.SilkS"), ("Value", "XIAO_Socket_2x7_P2.54mm", 11.0, "F.Fab")):
        out += [f'\t(property "{name}" "{val}"', f"\t\t(at 0 {y} 0)", f'\t\t(layer "{layer}")', f'\t\t(uuid "{u(name)}")',
                "\t\t(effects", "\t\t\t(font", "\t\t\t\t(size 1 1)", "\t\t\t\t(thickness 0.15)", "\t\t\t)", "\t\t)", "\t)"]
    out.append("\t(attr through_hole)")
    segs = [((-10.4, -8.9), (10.55, -8.9)), ((10.55, -8.9), (10.55, 8.9)), ((10.55, 8.9), (-10.4, 8.9)),
            ((-10.4, 8.9), (-10.4, -8.9)), ((10.55, -4.5), (12.05, -4.5)), ((12.05, -4.5), (12.05, 4.5)),
            ((12.05, 4.5), (10.55, 4.5))]
    for i, ((x0, y0), (x1, y1)) in enumerate(segs):
        out += [f"\t(fp_line", f"\t\t(start {x0} {y0})", f"\t\t(end {x1} {y1})", "\t\t(stroke", "\t\t\t(width 0.15)",
                "\t\t\t(type solid)", "\t\t)", '\t\t(layer "F.SilkS")', f'\t\t(uuid "{u("line", i)}")', "\t)"]
    for n in range(1, 15):
        px = 7.62 - 2.54 * (n - 1) if n <= 7 else -7.62 + 2.54 * (n - 8)
        py = -7.62 if n <= 7 else 7.62
        shape = "rect" if n == 1 else "circle"
        out += [f'\t(pad "{n}" thru_hole {shape}', f"\t\t(at {px:g} {py:g})", "\t\t(size 1.7 1.7)", "\t\t(drill 1)",
                '\t\t(layers "*.Cu" "*.Mask")', "\t\t(remove_unused_layers no)", f'\t\t(pinfunction "{names[n]}")',
                f'\t\t(uuid "{u("pad", n)}")', "\t)"]
    out += ["\t(embedded_fonts no)", ")"]
    return "\n".join(out) + "\n"


def write_lib_tables() -> None:
    libs = ["LED_SMD", "Capacitor_SMD", "Resistor_SMD", "Package_TO_SOT_SMD", "Connector_BarrelJack", "Fuse",
            "Capacitor_THT", "Diode_SMD", "Button_Switch_THT", "Connector_PinSocket_2.54mm", "MountingHole"]
    rows = "".join(
        '  (lib (name "%s")(type "KiCad")(uri "${KICAD9_FOOTPRINT_DIR}/%s.pretty")(options "")(descr ""))\n' % (n, n)
        for n in libs)
    rows += '  (lib (name "seattle-link-tracker")(type "KiCad")(uri "${KIPRJMOD}/seattle-link-tracker.pretty")(options "")(descr "Project footprints"))\n'
    with open(os.path.join(B.OUT_DIR, "fp-lib-table"), "w", encoding="utf8") as f:
        f.write("(fp_lib_table\n  (version 7)\n" + rows + ")\n")
    pretty = os.path.join(B.OUT_DIR, "seattle-link-tracker.pretty")
    os.makedirs(pretty, exist_ok=True)
    with open(os.path.join(pretty, "XIAO_Socket_2x7_P2.54mm.kicad_mod"), "w", encoding="utf8") as f:
        f.write(xiao_footprint_text())


def name_unconnected_pads() -> int:
    """Give every deliberately unconnected pad KiCad's standard 'unconnected-(REF-PIN-PadN)' net so the board
    stays in step with the schematic's no-connect flags."""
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
                pin = board_mcu.XIAO_PIN_NAMES[int(num)]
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
    mcu = board_mcu.build_mcu(lay, info)
    feed_strings(lay, info, mcu)
    print("  power straps:", add_power_straps())
    B.draw_map_art(lay)
    B.draw_titles(72.0, -164.0, 36.0)
    holes = ((-37.0, -166.0), (107.0, -166.0), (-37.0, 166.0), (60.0, 166.0), (-37.0, 6.0), (107.0, 40.0))
    for i, (hx, hy) in enumerate(holes, start=1):
        h = B.load_fp("MountingHole", "MountingHole_3.2mm_M3", f"H{i}", "M3", hx, hy, 0)
        B.register_footprint_pads(h)

    print("  named unconnected pads:", name_unconnected_pads())

    # zones: +5V on top, GND underneath
    inset = B.EDGE_MARGIN
    rect = (x0 + inset, y0 + inset, x1 - inset, y1 - inset)
    B.add_zone("F", "+5V", rect, priority=1)
    B.add_zone("B", "GND", rect, priority=1)

    C.board.Save(PCB_PATH)
    print("saved", PCB_PATH, C.stats)
    # zone filling segfaults on a never-saved board: reload, fill, save
    b2 = pcbnew.LoadBoard(PCB_PATH)
    pcbnew.ZONE_FILLER(b2).Fill(b2.Zones())
    pcbnew.SaveBoard(PCB_PATH, b2)
    print("zones filled and saved")
    # KiCad rewrites the project with defaults on save, so write ours last
    write_project()
    write_lib_tables()


if __name__ == "__main__":
    main()
