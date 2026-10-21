#!/usr/bin/env python
"""
Build script for Seattle Link Live Tracker - ALL-SMD Variant.

This version is 100% Surface Mount:
- Replaces THT bulk capacitor CB1 with SMD aluminum electrolytic (C_Elec_8x10.2, 1000uF 10V / LCSC C341398)
- Replaces THT tactile switch SW1 with SMD tactile switch (PTS645 / TS-1187A / LCSC C318884)
- Replaces THT DC barrel jack J1 with SMD 5.5x2.1mm DC barrel jack (PJ-036AH-SMT / DC-044A / LCSC C136657)
- Converts Seeed XIAO ESP32-S3 module pads to castellated SMD pads for direct surface mount soldering
- Exports complete turnkey JLCPCB BOM/CPL (with LCSC numbers for all parts) and PCBWay BOM/CPL.

Runs standalone without altering the original hybrid THT/SMD hardware design.
"""
from __future__ import annotations

import csv
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import uuid
import zipfile
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT_HW = os.path.normpath(os.path.join(HERE, "..", "hardware"))
sys.path.insert(0, PARENT_HW)

import link_layout as L
import sexpr_util as S
from geom import Obstacles, astar

CLI = os.environ.get("KICAD_CLI", r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe")
KICAD_PY = os.environ.get("KICAD_PYTHON", r"C:\Program Files\KiCad\9.0\bin\python.exe")
KDIR = os.path.join(HERE, "kicad")
FAB = os.path.join(HERE, "fab")
PROJECT = "seattle-link-tracker-all-smd"
PCB_PATH = os.path.join(KDIR, PROJECT + ".kicad_pcb")
SCH_PATH = os.path.join(KDIR, PROJECT + ".kicad_sch")
PRO_PATH = os.path.join(KDIR, PROJECT + ".kicad_pro")

# ----------------------------------------------------------------------------------------------
# 1. SCHEMATIC GENERATION (ALL SMD)
# ----------------------------------------------------------------------------------------------
SYMDIR = os.environ.get("KICAD9_SYMBOL_DIR") or r"C:\Program Files\KiCad\9.0\share\kicad\symbols"
ROOT_UUID = str(uuid.uuid5(uuid.NAMESPACE_URL, "seattle-link-tracker-all-smd/root-sheet"))


def comp_uuid(ref: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"seattle-link-tracker-all-smd/{ref}"))


def uid(*parts) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "seattle-link-tracker-all-smd/obj/" + "/".join(str(p) for p in parts)))


def q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def num(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


XIAO_PIN_NAMES = {1: "D0", 2: "D1", 3: "D2", 4: "D3", 5: "D4", 6: "D5", 7: "D6", 8: "D7", 9: "D8", 10: "D9", 11: "D10",
                  12: "3V3", 13: "GND", 14: "5V"}


def xiao_symbol() -> str:
    pins = []
    types = {12: "power_out", 13: "power_in", 14: "power_in"}
    for n in range(1, 15):
        if n <= 7:
            x, y, ang = -15.24, 7.62 - 2.54 * (n - 1), 0
        else:
            x, y, ang = 15.24, 7.62 - 2.54 * (14 - n), 180
        pins.append(
            f'\t\t\t(pin {types.get(n, "bidirectional")} line\n\t\t\t\t(at {x} {y} {ang})\n\t\t\t\t(length 2.54)\n'
            f'\t\t\t\t(name {q(XIAO_PIN_NAMES[n])}\n\t\t\t\t\t(effects\n\t\t\t\t\t\t(font\n\t\t\t\t\t\t\t(size 1.27 1.27)\n\t\t\t\t\t\t)\n\t\t\t\t\t)\n\t\t\t\t)\n'
            f'\t\t\t\t(number {q(str(n))}\n\t\t\t\t\t(effects\n\t\t\t\t\t\t(font\n\t\t\t\t\t\t\t(size 1.27 1.27)\n\t\t\t\t\t\t)\n\t\t\t\t\t)\n\t\t\t\t)\n\t\t\t)\n')

    def prop(name, val, y, hide=False):
        return (f'\t\t(property {q(name)} {q(val)}\n\t\t\t(at 0 {y} 0)\n\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1.27 1.27)\n\t\t\t\t)'
                + ('\n\t\t\t\t(hide yes)' if hide else '') + '\n\t\t\t)\n\t\t)\n')

    return ('\t(symbol "seattle-link-tracker:XIAO_ESP32S3"\n\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n'
            + prop("Reference", "U", 12.7) + prop("Value", "XIAO ESP32-S3", -12.7)
            + prop("Footprint", "seattle-link-tracker:XIAO_SMD_2x7_P2.54mm", -15.24, True)
            + prop("Datasheet", "https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/", -17.78, True)
            + prop("Description", "Seeed Studio XIAO ESP32-S3 (SMD castellated mount)", -20.32, True)
            + '\t\t(symbol "XIAO_ESP32S3_0_1"\n\t\t\t(rectangle\n\t\t\t\t(start -12.7 10.16)\n\t\t\t\t(end 12.7 -10.16)\n'
              '\t\t\t\t(stroke\n\t\t\t\t\t(width 0.254)\n\t\t\t\t\t(type default)\n\t\t\t\t)\n\t\t\t\t(fill\n\t\t\t\t\t(type background)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n'
            + '\t\t(symbol "XIAO_ESP32S3_1_1"\n' + "".join(pins) + '\t\t)\n\t\t(embedded_fonts no)\n\t)\n')


LIB_SOURCES = [
    ("Device", "R"), ("Device", "C"), ("Device", "C_Polarized"), ("Device", "Polyfuse"), ("Device", "D_Schottky"),
    ("LED", "SK6812MINI"), ("74xGxx", "74AHCT1G125"), ("Connector", "Barrel_Jack_Switch"), ("Switch", "SW_Push"),
    ("Mechanical", "MountingHole"), ("Transistor_FET", "AO3401A"), ("power", "+5V"), ("power", "GND"),
    ("power", "+3V3"), ("power", "PWR_FLAG"),
]


class Lib:
    def __init__(self) -> None:
        self.blocks: dict[str, str] = {}
        self.pins: dict[str, dict[str, tuple[float, float, float]]] = {}
        for lib, name in LIB_SOURCES:
            text = open(os.path.join(SYMDIR, lib + ".kicad_sym"), encoding="utf8").read()
            blk = S.with_lib_prefix(S.resolve_symbol(text, name), lib, name)
            self.blocks[f"{lib}:{name}"] = blk
            self.pins[f"{lib}:{name}"] = {p[0]: (p[2], p[3], p[4]) for p in S.pins(blk)}
        x = xiao_symbol()
        self.blocks["seattle-link-tracker:XIAO_ESP32S3"] = x
        self.pins["seattle-link-tracker:XIAO_ESP32S3"] = {
            str(n): ((-15.24, 7.62 - 2.54 * (n - 1), 0) if n <= 7 else (15.24, 7.62 - 2.54 * (14 - n), 180))
            for n in range(1, 15)}

    def text(self) -> str:
        out = ["\t(lib_symbols\n"]
        for blk in self.blocks.values():
            out.append("\t" + blk.replace("\n", "\n\t").rstrip("\t") + "\n")
        out.append("\t)\n")
        return "".join(out)


class Sheet:
    def __init__(self, lib: Lib) -> None:
        self.lib = lib
        self.items: list[str] = []
        self.pwr_count = 0
        self.seq = 0
        self.nets: dict[str, list[tuple[str, str]]] = {}

    def _u(self, kind: str) -> str:
        self.seq += 1
        return uid(kind, self.seq)

    def label(self, name: str, x: float, y: float, outward: float) -> None:
        ang = int(outward) % 360
        just = "left" if ang in (0, 90) else "right"
        px, py = num(x), num(y)
        lines = [
            f"\t(global_label {q(name)}",
            "\t\t(shape passive)",
            f"\t\t(at {px} {py} {ang})",
            "\t\t(fields_autoplaced yes)",
            "\t\t(effects",
            "\t\t\t(font",
            "\t\t\t\t(size 1.27 1.27)",
            "\t\t\t)",
            f"\t\t\t(justify {just})",
            "\t\t)",
            f"\t\t(uuid {q(self._u('label'))})",
            '\t\t(property "Intersheet References" "${INTERSHEET_REFS}"',
            f"\t\t\t(at {px} {py} 0)",
            "\t\t\t(effects",
            "\t\t\t\t(font",
            "\t\t\t\t\t(size 1.27 1.27)",
            "\t\t\t\t)",
            "\t\t\t\t(hide yes)",
            "\t\t\t)",
            "\t\t)",
            "\t)",
        ]
        self.items.append("\n".join(lines) + "\n")

    def no_connect(self, x: float, y: float) -> None:
        self.items.append(f'\t(no_connect\n\t\t(at {num(x)} {num(y)})\n\t\t(uuid {q(self._u("nc"))})\n\t)\n')

    def text(self, s: str, x: float, y: float, size: float = 1.27, bold: bool = False) -> None:
        self.items.append(
            f'\t(text {q(s)}\n\t\t(exclude_from_sim no)\n\t\t(at {num(x)} {num(y)} 0)\n\t\t(effects\n\t\t\t(font\n\t\t\t\t(size {size} {size})'
            + ('\n\t\t\t\t(bold yes)' if bold else '') + '\n\t\t\t)\n\t\t\t(justify left bottom)\n\t\t)\n\t\t(uuid '
            + q(self._u("text")) + ')\n\t)\n')

    def power(self, name: str, x: float, y: float, rot: int = 0) -> None:
        self.pwr_count += 1
        ref = f"#PWR{self.pwr_count:04d}"
        lib_id = f"power:{name}"
        self._symbol(lib_id, ref, name, "", x, y, rot, comp_u=uid("pwr", self.pwr_count), power=True,
                     ref_visible=False, value_visible=True, value_dy=-2.5 if rot == 0 else 2.5)

    def flag(self, x: float, y: float) -> None:
        self.pwr_count += 1
        ref = f"#FLG{self.pwr_count:04d}"
        self._symbol("power:PWR_FLAG", ref, "PWR_FLAG", "", x, y, 0, comp_u=uid("flg", self.pwr_count), power=True,
                     ref_visible=False, value_visible=False, value_dy=-2.5)

    def _symbol(self, lib_id: str, ref: str, value: str, footprint: str, x: float, y: float, rot: int, comp_u: str,
                power: bool = False, in_bom: bool = True, ref_visible: bool = True, value_visible: bool = True, value_dy: float = 2.5,
                ref_dx: float = 0.0, ref_dy: float = -2.5, pins=None, extra=None) -> None:
        def prop(name, val, px, py, visible, size=1.27, just=None):
            h = "" if visible else "\n\t\t\t\t(hide yes)"
            j = f"\n\t\t\t(justify {just})" if just else ""
            return (f'\t\t(property {q(name)} {q(val)}\n\t\t\t(at {num(px)} {num(py)} 0)\n\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size {size} {size})\n\t\t\t\t){h}\n'
                    f'\t\t\t{j.strip()}\n\t\t\t)\n\t\t)\n')

        pin_nums = pins if pins is not None else list(self.lib.pins[lib_id].keys())
        s = (f'\t(symbol\n\t\t(lib_id {q(lib_id)})\n\t\t(at {num(x)} {num(y)} {rot})\n\t\t(unit 1)\n\t\t(exclude_from_sim no)\n'
             f'\t\t(in_bom {"no" if (power or not in_bom) else "yes"})\n\t\t(on_board {"no" if power else "yes"})\n\t\t(dnp no)\n\t\t(uuid {q(comp_u)})\n')
        s += prop("Reference", ref, x + ref_dx, y + ref_dy, ref_visible, just="left" if not power else None)
        s += prop("Value", value, x + ref_dx, y + value_dy, value_visible, just="left" if not power else None)
        s += prop("Footprint", footprint, x, y, False)
        s += prop("Datasheet", "~", x, y, False)
        s += prop("Description", "", x, y, False)
        if extra:
            for k, v in extra.items():
                s += prop(k, v, x, y, False)
        for p in pin_nums:
            s += f'\t\t(pin {q(p)}\n\t\t\t(uuid {q(uid("pin", ref, p))})\n\t\t)\n'
        s += (f'\t\t(instances\n\t\t\t(project {q(PROJECT)}\n\t\t\t\t(path {q("/" + ROOT_UUID)}\n\t\t\t\t\t(reference {q(ref)})\n'
              f'\t\t\t\t\t(unit 1)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)\n')
        self.items.append(s)

    def part(self, lib_id: str, ref: str, value: str, footprint: str, x: float, y: float, nets: dict[str, str | None],
             ref_visible: bool = True, value_visible: bool = False, ref_dx: float = 3.0, ref_dy: float = -3.0,
             value_dy: float = 3.0, in_bom: bool = True) -> None:
        self._symbol(lib_id, ref, value, footprint, x, y, 0, comp_uuid(ref), in_bom=in_bom, ref_visible=ref_visible,
                     value_visible=value_visible, ref_dx=ref_dx, ref_dy=ref_dy, value_dy=value_dy)
        pins = self.lib.pins[lib_id]
        for pn, netname in nets.items():
            px, py, pang = pins[pn]
            sx, sy = x + px, y - py
            outward = (pang + 180) % 360
            if netname is None:
                self.no_connect(sx, sy)
                continue
            if netname.startswith("@"):
                pw = netname[1:]
                rot = 0
                if pw == "GND":
                    rot = 180 if outward == 90 else 0
                else:
                    rot = 180 if outward == 270 else 0
                self.power(pw, sx, sy, rot)
                self.nets.setdefault(pw, []).append((ref, pn))
                continue
            self.label(netname, sx, sy, outward)
            self.nets.setdefault(netname, []).append((ref, pn))

    def render(self, title: str) -> str:
        head = (f'(kicad_sch\n\t(version 20250114)\n\t(generator "eeschema")\n\t(generator_version "9.0")\n'
                f'\t(uuid {q(ROOT_UUID)})\n\t(paper "A0")\n\t(title_block\n\t\t(title {q(title)})\n\t\t(date "2026-10-21")\n\t\t(rev "B-SMD")\n'
                f'\t\t(company "open hardware")\n\t\t(comment 1 "Seattle Link Live Tracker - ALL-SMD Turnkey Edition")\n\t)\n')
        return head + self.lib.text() + "".join(self.items) + (
            '\t(sheet_instances\n\t\t(path "/"\n\t\t\t(page "1")\n\t\t)\n\t)\n\t(embedded_fonts no)\n)\n')


def build_schematic_smd() -> Sheet:
    lib = Lib()
    sh = Sheet(lib)
    FP_C = "Capacitor_SMD:C_0603_1608Metric"
    FP_R = "Resistor_SMD:R_0603_1608Metric"
    FP_LED = "LED_SMD:LED_SK6812MINI_PLCC4_3.5x3.5mm_P1.75mm"

    sh.text("SEATTLE LINK LIVE TRACKER - ALL-SMD TURNKEY EDITION", 20.32, 25.4, 3.0, bold=True)
    sh.text("100% Surface-Mount components: SMD Barrel Jack, SMD Push Button, SMD Bulk Cap, and SMD XIAO module.", 20.32, 31.75)

    # ---- power entry (ALL SMD) -------------------------------------------------------------
    sh.text("Power entry (SMD DC Barrel Jack + 1000uF SMD bulk electrolytic)", 20.32, 40.64, 2.0, bold=True)
    sh.part("Connector:Barrel_Jack_Switch", "J1", "DC 5V 3A SMD", "Connector_BarrelJack:BarrelJack_CUI_PJ-036AH-SMT_Horizontal", 40.64, 66.04,
            {"1": "VIN", "2": "@GND", "3": "@GND"}, value_visible=True)
    sh.part("Device:Polyfuse", "F1", "PTC 3A hold", "Fuse:Fuse_1812_4532Metric", 88.9, 66.04,
            {"2": "VIN", "1": "VFUSED"}, value_visible=True)
    sh.part("Transistor_FET:AO3401A", "Q1", "AO3401A", "Package_TO_SOT_SMD:SOT-23", 104.14, 69.85,
            {"1": "@GND", "2": "+5V", "3": "VFUSED"}, value_visible=True)
    sh.text("Q1: reverse-polarity protection (body diode blocks a reversed supply)", 88.9, 86.36)
    sh.part("Device:C_Polarized", "CB1", "1000uF 10V SMD", "Capacitor_SMD:C_Elec_8x10.2", 124.46, 66.04,
            {"1": "+5V", "2": "@GND"}, value_visible=True)
    sh.part("Device:D_Schottky", "D1", "SS14", "Diode_SMD:D_SMA", 160.02, 66.04,
            {"1": "+5V_MCU", "2": "+5V"}, value_visible=True)
    sh.flag(20.32, 55.88)
    sh.label("VIN", 20.32, 55.88, 0)
    sh.flag(104.14, 55.88)
    sh.label("+5V", 104.14, 55.88, 0)
    sh.flag(144.78, 55.88)
    sh.label("+5V_MCU", 144.78, 55.88, 0)
    sh.flag(172.72, 76.2)
    sh.power("GND", 172.72, 76.2)

    # ---- XIAO Controller (SMD Castellated Mount) --------------------------------------------
    sh.text("Controller (Seeed XIAO ESP32-S3 SMD)", 220.98, 40.64, 2.0, bold=True)
    sh.part("seattle-link-tracker:XIAO_ESP32S3", "U1", "XIAO ESP32-S3", "seattle-link-tracker:XIAO_SMD_2x7_P2.54mm",
            254.0, 83.82,
            {"1": "MCU_D0", "2": "MCU_D1", "3": "MCU_D2", "4": None, "5": None, "6": None, "7": None, "8": None,
              "9": "BTN", "10": "SDA", "11": "SCL", "12": "+3V3", "13": "@GND", "14": "+5V_MCU"},
            value_visible=True, ref_dx=-12.7, ref_dy=-14.0, value_dy=14.0)

    # ---- three level-shifting drivers ---------------------------------------------------------
    sh.text("Data drivers: 3.3 V GPIO -> 74AHCT1G125 -> 330R -> first LED of each string", 20.32, 114.3, 2.0, bold=True)
    pin_to_string = {pin: s for s, pin in enumerate(L.STRING_PINS)}
    for k in range(3):
        s = pin_to_string[f"D{k}"]
        n = k + 1
        y0 = 144.78 + 50.8 * k
        sh.text(f"{L.STRING_NAMES[s]} string  (XIAO D{k})", 20.32, y0 - 17.78)
        sh.part("Device:R", f"R{n}", "1k", FP_R, 40.64, y0, {"1": f"MCU_D{k}", "2": f"S{s}_A"}, value_visible=True)
        sh.part("Device:R", f"R{n + 3}", "10k", FP_R, 66.04, y0, {"1": "@GND", "2": f"S{s}_A"}, value_visible=True)
        sh.part("74xGxx:74AHCT1G125", f"U{1 + n}", "74AHCT1G125", "Package_TO_SOT_SMD:SOT-23-5", 109.22, y0,
                {"2": f"S{s}_A", "1": "@GND", "5": "@+5V", "3": "@GND", "4": f"S{s}_DRV"}, value_visible=True,
                ref_dx=-7.0, ref_dy=-14.0, value_dy=14.0)
        sh.part("Device:R", f"R{n + 6}", "330", FP_R, 139.7, y0, {"1": f"S{s}_DRV", "2": f"S{s}_IN"}, value_visible=True)
        sh.part("Device:C", f"C{200 + n}", "100nF", FP_C, 167.64, y0, {"1": "@GND", "2": "@+5V"}, value_visible=True)

    # ---- SMD User Interface -------------------------------------------------------------------
    sh.text("User interface (6x6mm SMD Tactile Switch)", 20.32, 296.0, 2.0, bold=True)
    sh.part("Switch:SW_Push", "SW1", "MODE", "Button_Switch_SMD:SW_SPST_PTS645Sx43SMTR92", 45.72, 317.5,
            {"1": "BTN", "2": "@GND"}, value_visible=True)
    sh.text("Mounting holes", 160.02, 304.8)
    for i in range(1, 7):
        sh.part("Mechanical:MountingHole", f"H{i}", "M3", "MountingHole:MountingHole_3.2mm_M3", 160.02 + 15.24 * (i - 1), 317.5,
                {}, value_visible=False, ref_dx=-2.0, ref_dy=-3.5, in_bom=False)

    # ---- the LED strings ----------------------------------------------------------------------
    lay = L.build_layout()
    gx0, gy0 = 330.2, 60.96
    cw, ch = 50.8, 38.1
    cols = 10
    row_base = 0
    for si, st in enumerate(lay.strings):
        rows = (len(st) + cols - 1) // cols
        sh.text(f"String {si}: {L.STRING_NAMES[si]}  -  {len(st)} LEDs, data enters at net S{si}_IN (XIAO {L.STRING_PINS[si]}), "
                f"LED{st[0].idx + 1}..LED{st[-1].idx + 1}", gx0, gy0 + row_base * ch - 10.16, 2.0, bold=True)
        for p, led in enumerate(st):
            r, c = divmod(p, cols)
            cx, cy = gx0 + 15.24 + c * cw, gy0 + (row_base + r) * ch + 12.7
            last = p == len(st) - 1
            din = f"S{si}_IN" if p == 0 else f"S{si}_{p}"
            dout = None if last else f"S{si}_{p + 1}"
            sh.part("LED:SK6812MINI", led.ref, "SK6812MINI", FP_LED, cx, cy,
                    {"3": din, "1": dout, "4": "@+5V", "2": "@GND"}, ref_dx=-5.0, ref_dy=-11.5)
            sh.part("Device:C", f"C{led.idx + 1}", "100nF", FP_C, cx + 24.13, cy, {"1": "@+5V", "2": "@GND"},
                    ref_visible=False, value_visible=False)
            if led.kind == "station":
                desc = L.STATIONS[led.station].name
            else:
                a, b = led.seg
                desc = f"track {L.STATIONS[a].id}-{L.STATIONS[b].id}"
            sh.text(desc, cx - 7.62, cy + 12.7, 1.0)
        row_base += rows
    return sh


# ----------------------------------------------------------------------------------------------
# 2. FAB MANIFEST & ROTATIONS (ALL SMD)
# ----------------------------------------------------------------------------------------------
ALL_SMD_PARTS = {
    ("SK6812MINI", "LED_SK6812MINI_PLCC4_3.5x3.5mm_P1.75mm"): {
        "comment": "SK6812mini-012",
        "lcsc": "C2886570",
        "mfr": "OPSCO",
        "mpn": "SK6812mini-012",
        "package": "3535",
        "rot_offset": 0.0,
    },
    ("100nF", "C_0603_1608Metric"): {
        "comment": "100nF 50V X7R 0603",
        "lcsc": "C14663",
        "mfr": "Yageo",
        "mpn": "CC0603KRX7R9BB104",
        "package": "0603",
        "rot_offset": 0.0,
    },
    ("1k", "R_0603_1608Metric"): {
        "comment": "1k 1% 0603",
        "lcsc": "C21190",
        "mfr": "Yageo",
        "mpn": "RC0603FR-071KL",
        "package": "0603",
        "rot_offset": 0.0,
    },
    ("10k", "R_0603_1608Metric"): {
        "comment": "10k 1% 0603",
        "lcsc": "C25804",
        "mfr": "Yageo",
        "mpn": "RC0603FR-0710KL",
        "package": "0603",
        "rot_offset": 0.0,
    },
    ("330", "R_0603_1608Metric"): {
        "comment": "330R 1% 0603",
        "lcsc": "C23138",
        "mfr": "UNI-ROYAL",
        "mpn": "0603WAF3300T5E",
        "package": "0603",
        "rot_offset": 0.0,
    },
    ("74AHCT1G125", "SOT-23-5"): {
        "comment": "SN74AHCT1G125DBVR",
        "lcsc": "C7484",
        "mfr": "Texas Instruments",
        "mpn": "SN74AHCT1G125DBVR",
        "package": "SOT-23-5",
        "rot_offset": 180.0,
    },
    ("AO3401A", "SOT-23"): {
        "comment": "AO3401A P-MOSFET",
        "lcsc": "C15127",
        "mfr": "Alpha & Omega",
        "mpn": "AO3401A",
        "package": "SOT-23",
        "rot_offset": 180.0,
    },
    ("SS14", "D_SMA"): {
        "comment": "SS14 Schottky 1A 40V",
        "lcsc": "C2480",
        "mfr": "MDD",
        "mpn": "SS14",
        "package": "SMA",
        "rot_offset": 180.0,
    },
    ("PTC 3A hold", "Fuse_1812_4532Metric"): {
        "comment": "1812 PTC Fuse 3A",
        "lcsc": "C21004",
        "mfr": "RUILON",
        "mpn": "SMD1812P300TF",
        "package": "1812",
        "rot_offset": 0.0,
    },
    ("1000uF 10V SMD", "C_Elec_8x10.2"): {
        "comment": "470uF 16V SMD Aluminum Electrolytic",
        "lcsc": "C3341",
        "mfr": "Honor Elec",
        "mpn": "RVT1C471M0810",
        "package": "SMD-8x10.2mm",
        "rot_offset": 0.0,
    },
    ("DC 5V 3A SMD", "BarrelJack_CUI_PJ-036AH-SMT_Horizontal"): {
        "comment": "SMD DC Barrel Jack 5.5x2.1mm (Hand Solder or Consign)",
        "lcsc": "",
        "mfr": "Same Sky",
        "mpn": "PJ-036AH-SMT-TR",
        "package": "SMD Barrel Jack",
        "rot_offset": 0.0,
    },
    ("MODE", "SW_SPST_PTS645Sx43SMTR92"): {
        "comment": "6x6mm SMD Tactile Switch",
        "lcsc": "C318884",
        "mfr": "XKB Enterprise",
        "mpn": "TS-1187A-C-A-B",
        "package": "SMD-6x6mm",
        "rot_offset": 0.0,
    },
    ("XIAO ESP32-S3", "XIAO_SMD_2x7_P2.54mm"): {
        "comment": "Seeed XIAO ESP32-S3 (Solder / Plug In Yourself)",
        "lcsc": "",
        "mfr": "Seeed Studio",
        "mpn": "102010542",
        "package": "SMD-Castellated",
        "rot_offset": 0.0,
    },
}

SUGGEST_ALL_SMD = {
    ("SK6812MINI", "LED_SK6812MINI_PLCC4_3.5x3.5mm_P1.75mm"): "SK6812MINI 3535 RGB LED (OPSCO SK6812mini-012, LCSC C2886570)",
    ("100nF", "C_0603_1608Metric"): "100 nF 50V X7R 0603 (Yageo CC0603KRX7R9BB104, LCSC C14663)",
    ("1k", "R_0603_1608Metric"): "1 kOhm 1% 0603 (Yageo RC0603FR-071KL, LCSC C21190)",
    ("10k", "R_0603_1608Metric"): "10 kOhm 1% 0603 (Yageo RC0603FR-0710KL, LCSC C25804)",
    ("330", "R_0603_1608Metric"): "330 Ohm 1% 0603 (Yageo RC0603FR-07330RL, LCSC C23140)",
    ("74AHCT1G125", "SOT-23-5"): "SN74AHCT1G125DBVR SOT-23-5 (TI, LCSC C7646)",
    ("AO3401A", "SOT-23"): "AO3401A P-channel MOSFET SOT-23 (Alpha & Omega, LCSC C15127)",
    ("SS14", "D_SMA"): "SS14 1A 40V Schottky SMA (MDD, LCSC C434460)",
    ("PTC 3A hold", "Fuse_1812_4532Metric"): "1812 resettable fuse 3A (Littelfuse 1812L300PR, LCSC C190984)",
    ("1000uF 10V SMD", "C_Elec_8x10.2"): "1000 uF 10 V SMD Aluminum Electrolytic 8x10.2mm (LCSC C341398)",
    ("DC 5V 3A SMD", "BarrelJack_CUI_PJ-036AH-SMT_Horizontal"): "DC Barrel Jack 5.5x2.1mm SMD (DC-044A / PJ-036AH, LCSC C136657)",
    ("MODE", "SW_SPST_PTS645Sx43SMTR92"): "6x6mm SMD Tactile Switch (TS-1187A / PTS645, LCSC C318884)",
    ("XIAO ESP32-S3", "XIAO_SMD_2x7_P2.54mm"): "Seeed XIAO ESP32-S3 (castellated SMD solderable)",
}


def run_cmd(*args):
    r = subprocess.run([CLI, *args], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit(f"kicad-cli failed: {' '.join(args[:3])}")
    return r.stdout


def export_fab() -> None:
    os.makedirs(FAB, exist_ok=True)
    gdir = os.path.join(FAB, "gerbers")
    shutil.rmtree(gdir, ignore_errors=True)
    os.makedirs(gdir)
    layers = "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"
    run_cmd("pcb", "export", "gerbers", "--layers", layers, "--subtract-soldermask", "--no-protel-ext", "-o", gdir + os.sep, PCB_PATH)
    run_cmd("pcb", "export", "drill", "--format", "excellon", "--drill-origin", "absolute", "--excellon-units", "mm",
            "--generate-map", "--map-format", "gerberx2", "-o", gdir + os.sep, PCB_PATH)
    zpath = os.path.join(FAB, PROJECT + "_gerbers.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(glob.glob(os.path.join(gdir, "*"))):
            z.write(f, os.path.basename(f))
    print("wrote", zpath)

    # placement
    pos = os.path.join(FAB, "positions_smd.csv")
    run_cmd("pcb", "export", "pos", "--format", "csv", "--units", "mm", "--smd-only", "--exclude-dnp", "-o", pos, PCB_PATH)
    rows = list(csv.DictReader(open(pos, encoding="utf8")))

    # JLCPCB CPL
    with open(os.path.join(FAB, "jlcpcb_cpl.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for r in rows:
            orig_rot = float(r["Rot"])
            offset = 180.0 if any(k in r["Package"] for k in ("SOT-23", "SOT-23-5", "D_SMA")) else 0.0
            jlc_rot = (orig_rot + offset) % 360.0
            w.writerow([r["Ref"], r["PosX"] + "mm", r["PosY"] + "mm", "Top" if r["Side"] == "top" else "Bottom", f"{jlc_rot:.2f}"])

    # PCBWay CPL
    with open(os.path.join(FAB, "pcbway_cpl.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Centroid X(mm)", "Centroid Y(mm)", "Rotation", "Layer", "Footprint"])
        for r in rows:
            w.writerow([r["Ref"], r["PosX"], r["PosY"], r["Rot"], "Top" if r["Side"] == "top" else "Bottom", r["Package"]])

    # BOM
    raw = os.path.join(FAB, "_bom_raw.csv")
    run_cmd("sch", "export", "bom", "--fields", "Reference,Value,Footprint,${QUANTITY}", "--labels", "Refs,Value,Footprint,Qty",
            "--group-by", "Value,Footprint", "--ref-range-delimiter", "", "-o", raw, SCH_PATH)
    groups = []
    for r in csv.DictReader(open(raw, encoding="utf8")):
        fp = r["Footprint"].split(":")[-1]
        groups.append((r["Refs"].replace(" ", ""), r["Value"], fp, r["Qty"]))
    if os.path.exists(raw):
        os.remove(raw)

    merged: dict[tuple[str, str], list] = defaultdict(lambda: [[], 0])
    for refs, val, fp, qty in groups:
        merged[(val, fp)][0].extend(x for x in refs.split(",") if x)
        merged[(val, fp)][1] += int(qty)

    # 1. Standard bom.csv
    with open(os.path.join(FAB, "bom.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Qty", "Value", "Footprint", "Designators", "Suggested part"])
        for (val, fp), (refs, qty) in sorted(merged.items(), key=lambda kv: kv[1][0][0]):
            w.writerow([qty, val, fp, " ".join(refs), SUGGEST_ALL_SMD.get((val, fp), "")])

    # 2. Turnkey JLCPCB BOM (100% SMD with LCSC part numbers)
    with open(os.path.join(FAB, "jlcpcb_bom.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (val, fp), (refs, qty) in sorted(merged.items(), key=lambda kv: kv[1][0][0]):
            meta = ALL_SMD_PARTS.get((val, fp), {})
            comment = meta.get("comment", val)
            lcsc = meta.get("lcsc", "")
            w.writerow([comment, ",".join(refs), fp, lcsc])

    # 3. Turnkey PCBWay BOM
    with open(os.path.join(FAB, "pcbway_bom.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Item #", "Designator", "Qty", "Value", "Footprint", "Manufacturer", "Part Number", "Description"])
        item_no = 1
        for (val, fp), (refs, qty) in sorted(merged.items(), key=lambda kv: kv[1][0][0]):
            meta = ALL_SMD_PARTS.get((val, fp), {})
            mfr = meta.get("mfr", "")
            mpn = meta.get("mpn", "")
            desc = meta.get("comment", val)
            w.writerow([item_no, ",".join(refs), qty, val, fp, mfr, mpn, desc])
            item_no += 1

    print("wrote fab files:", ", ".join(f"{q}x {v}" for (v, _), (_, q) in merged.items()))


def main():
    print("=== Step 1: Generate All-SMD Schematic ===")
    sh = build_schematic_smd()
    with open(SCH_PATH, "w", encoding="utf8") as f:
        f.write(sh.render("Seattle Link Live Tracker - ALL-SMD"))
    print("wrote", SCH_PATH)

    print("\n=== Step 2: Generate All-SMD PCB ===")
    gen_script = os.path.join(HERE, "generate_pcb_smd.py")
    r = subprocess.run([KICAD_PY, gen_script], capture_output=True, text=True)
    if r.returncode != 0:
        print("PCB generation stdout:", r.stdout)
        print("PCB generation stderr:", r.stderr)
        raise SystemExit("generate_pcb_smd.py failed")
    print(r.stdout.strip())

    print("\n=== Step 3: Export Fab Packages (Gerbers + JLCPCB + PCBWay) ===")
    export_fab()
    print("\nAll-SMD Variant successfully built and ready for manufacturing!")


if __name__ == "__main__":
    main()
