#!/usr/bin/env python
"""
Generate the KiCad 9 schematic for the Seattle Link Live Tracker.

    python hardware/generate_schematic.py

One flat sheet: the controller/power section on the left and a grid of 115 LED cells on the right (3 strings).
Every connection is made with net labels / power symbols placed directly on pin ends, so the generator never has to
route wires.  Reference designators, values, footprints, pin numbers and net names are exactly the ones used by
generate_board.py; `kicad-cli pcb drc --schematic-parity` verifies that the two agree.
"""
from __future__ import annotations

import os
import re
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import link_layout as L  # noqa: E402
import sexpr_util as S  # noqa: E402

SYMDIR = os.environ.get("KICAD9_SYMBOL_DIR") or r"C:\Program Files\KiCad\9.0\share\kicad\symbols"
OUT = os.path.join(HERE, "kicad", "seattle-link-tracker.kicad_sch")
PROJECT = "seattle-link-tracker"
ROOT_UUID = str(uuid.uuid5(uuid.NAMESPACE_URL, "seattle-link-tracker/root-sheet"))


def comp_uuid(ref: str) -> str:            # must equal build_board.comp_uuid
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"seattle-link-tracker/{ref}"))


def uid(*parts) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "seattle-link-tracker/obj/" + "/".join(str(p) for p in parts)))


def q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def num(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


# ----------------------------------------------------------------------------------------------
# library symbols
# ----------------------------------------------------------------------------------------------
XIAO_PIN_NAMES = {1: "D0", 2: "D1", 3: "D2", 4: "D3", 5: "D4", 6: "D5", 7: "D6", 8: "D7", 9: "D8", 10: "D9", 11: "D10",
                  12: "3V3", 13: "GND", 14: "5V"}


def xiao_symbol() -> str:
    pins = []
    types = {12: "power_out", 13: "power_in", 14: "power_in"}
    for n in range(1, 15):
        if n <= 7:
            x, y, ang = -15.24, 7.62 - 2.54 * (n - 1), 0
        else:                      # right column, 14 at the top ... 8 at the bottom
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
            + prop("Footprint", "seattle-link-tracker:XIAO_Socket_2x7_P2.54mm", -15.24, True)
            + prop("Datasheet", "https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/", -17.78, True)
            + prop("Description", "Seeed Studio XIAO ESP32-S3 (also fits XIAO ESP32-C3/C6 footprint)", -20.32, True)
            + '\t\t(symbol "XIAO_ESP32S3_0_1"\n\t\t\t(rectangle\n\t\t\t\t(start -12.7 10.16)\n\t\t\t\t(end 12.7 -10.16)\n'
              '\t\t\t\t(stroke\n\t\t\t\t\t(width 0.254)\n\t\t\t\t\t(type default)\n\t\t\t\t)\n\t\t\t\t(fill\n\t\t\t\t\t(type background)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n'
            + '\t\t(symbol "XIAO_ESP32S3_1_1"\n' + "".join(pins) + '\t\t)\n\t\t(embedded_fonts no)\n\t)\n')


LIB_SOURCES = [  # (lib file, symbol name)
    ("Device", "R"), ("Device", "C"), ("Device", "C_Polarized"), ("Device", "Polyfuse"), ("Device", "D_Schottky"),
    ("LED", "SK6812MINI"), ("74xGxx", "74AHCT1G125"), ("Connector", "Barrel_Jack_Switch"), ("Switch", "SW_Push"),
    ("Connector_Generic", "Conn_01x04"), ("Mechanical", "MountingHole"), ("Transistor_FET", "AO3401A"), ("power", "+5V"), ("power", "GND"),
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
            # indent the block by one tab so it nests under lib_symbols
            out.append("\t" + blk.replace("\n", "\n\t").rstrip("\t") + "\n")
        out.append("\t)\n")
        return "".join(out)


# ----------------------------------------------------------------------------------------------
# sheet writer
# ----------------------------------------------------------------------------------------------
class Sheet:
    def __init__(self, lib: Lib) -> None:
        self.lib = lib
        self.items: list[str] = []
        self.pwr_count = 0
        self.seq = 0
        self.nets: dict[str, list[tuple[str, str]]] = {}      # net -> [(ref, pin)]

    def _u(self, kind: str) -> str:
        self.seq += 1
        return uid(kind, self.seq)

    # ---- primitives ----
    def label(self, name: str, x: float, y: float, outward: float) -> None:
        """Global label: net names stay exactly as written (no sheet prefix), matching the PCB net names."""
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

    # ---- components ----
    def part(self, lib_id: str, ref: str, value: str, footprint: str, x: float, y: float, nets: dict[str, str | None],
             ref_visible: bool = True, value_visible: bool = False, ref_dx: float = 3.0, ref_dy: float = -3.0,
             value_dy: float = 3.0, in_bom: bool = True) -> None:
        """Place a symbol (rot 0) and tie each listed pin to a net.
        nets: pin number -> net name | None (no-connect) | '@GND' / '@+5V' ... (power symbol)."""
        self._symbol(lib_id, ref, value, footprint, x, y, 0, comp_uuid(ref), in_bom=in_bom, ref_visible=ref_visible,
                     value_visible=value_visible, ref_dx=ref_dx, ref_dy=ref_dy, value_dy=value_dy)
        pins = self.lib.pins[lib_id]
        for pn, netname in nets.items():
            px, py, pang = pins[pn]
            sx, sy = x + px, y - py                 # symbol pin end on the sheet
            outward = (pang + 180) % 360
            if netname is None:
                self.no_connect(sx, sy)
                continue
            if netname.startswith("@"):
                pw = netname[1:]
                rot = 0
                if pw == "GND":
                    rot = 180 if outward == 90 else 0       # symbol graphic must point away from the part
                else:
                    rot = 180 if outward == 270 else 0
                self.power(pw, sx, sy, rot)
                self.nets.setdefault(pw, []).append((ref, pn))
                continue
            self.label(netname, sx, sy, outward)
            self.nets.setdefault(netname, []).append((ref, pn))

    def render(self, title: str) -> str:
        head = (f'(kicad_sch\n\t(version 20250114)\n\t(generator "eeschema")\n\t(generator_version "9.0")\n'
                f'\t(uuid {q(ROOT_UUID)})\n\t(paper "A0")\n\t(title_block\n\t\t(title {q(title)})\n\t\t(date "2026-10-11")\n\t\t(rev "A")\n'
                f'\t\t(company "open hardware")\n\t\t(comment 1 "Generated by hardware/generate_schematic.py - edit link_layout.py, not this file")\n\t)\n')
        return head + self.lib.text() + "".join(self.items) + (
            '\t(sheet_instances\n\t\t(path "/"\n\t\t\t(page "1")\n\t\t)\n\t)\n\t(embedded_fonts no)\n)\n')


# ----------------------------------------------------------------------------------------------
def build() -> Sheet:
    lib = Lib()
    sh = Sheet(lib)
    FP_C = "Capacitor_SMD:C_0603_1608Metric"
    FP_R = "Resistor_SMD:R_0603_1608Metric"
    FP_LED = "LED_SMD:LED_SK6812MINI_PLCC4_3.5x3.5mm_P1.75mm"

    sh.text("SEATTLE LINK LIVE TRACKER - controller, power and 3 data drivers", 20.32, 25.4, 3.0, bold=True)
    sh.text("5V supply in. The XIAO is fed through D1 so USB can never back-feed the LED rail.", 20.32, 31.75)

    # ---- power entry ------------------------------------------------------------------------
    sh.text("Power entry", 20.32, 40.64, 2.0, bold=True)
    sh.part("Connector:Barrel_Jack_Switch", "J1", "DC 5V 3A", "Connector_BarrelJack:BarrelJack_Horizontal", 40.64, 66.04,
            {"1": "VIN", "2": "@GND", "3": None}, value_visible=True)
    sh.part("Device:Polyfuse", "F1", "PTC 3A hold", "Fuse:Fuse_1812_4532Metric", 88.9, 66.04,
            {"2": "VIN", "1": "VFUSED"}, value_visible=True)
    sh.part("Transistor_FET:AO3401A", "Q1", "AO3401A", "Package_TO_SOT_SMD:SOT-23", 104.14, 69.85,
            {"1": "@GND", "2": "+5V", "3": "VFUSED"}, value_visible=True)
    sh.text("Q1: reverse-polarity protection (body diode blocks a reversed supply)", 88.9, 86.36)
    sh.part("Device:C_Polarized", "CB1", "1000uF 10V", "Capacitor_THT:CP_Radial_D8.0mm_P3.50mm", 124.46, 66.04,
            {"1": "+5V", "2": "@GND"}, value_visible=True)
    sh.part("Device:D_Schottky", "D1", "SS14", "Diode_SMD:D_SMA", 160.02, 66.04,
            {"1": "+5V_MCU", "2": "+5V"}, value_visible=True)
    sh.flag(20.32, 55.88)      # placeholders for ERC: power flags sit on the nets they declare as sources
    sh.label("VIN", 20.32, 55.88, 0)
    sh.flag(104.14, 55.88)
    sh.label("+5V", 104.14, 55.88, 0)
    sh.flag(144.78, 55.88)
    sh.label("+5V_MCU", 144.78, 55.88, 0)
    sh.flag(172.72, 76.2)
    sh.power("GND", 172.72, 76.2)

    # ---- XIAO ----------------------------------------------------------------------------------
    sh.text("Controller", 220.98, 40.64, 2.0, bold=True)
    sh.part("seattle-link-tracker:XIAO_ESP32S3", "U1", "XIAO ESP32-S3", "seattle-link-tracker:XIAO_Socket_2x7_P2.54mm",
            254.0, 83.82,
            {"1": "MCU_D0", "2": "MCU_D1", "3": "MCU_D2", "4": None, "5": None, "6": None, "7": None, "8": None,
             "9": "BTN", "10": "SDA", "11": "SCL", "12": "+3V3", "13": "@GND", "14": "+5V_MCU"},
            value_visible=True, ref_dx=-12.7, ref_dy=-14.0, value_dy=14.0)
    sh.text("D0 -> east string   D1 -> trunk string   D2 -> south string", 220.98, 109.22)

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

    # ---- user interface -----------------------------------------------------------------------
    sh.text("User interface and spare I2C header", 20.32, 296.0, 2.0, bold=True)
    sh.part("Switch:SW_Push", "SW1", "MODE", "Button_Switch_THT:SW_PUSH_6mm", 45.72, 317.5,
            {"1": "BTN", "2": "@GND"}, value_visible=True)
    sh.part("Connector_Generic:Conn_01x04", "J2", "I2C", "Connector_PinSocket_2.54mm:PinSocket_1x04_P2.54mm_Vertical", 111.76, 317.5,
            {"1": "SDA", "2": "SCL", "3": "+3V3", "4": "@GND"}, value_visible=True)
    sh.text("Mounting holes", 160.02, 304.8)
    for i in range(1, 7):
        sh.part("Mechanical:MountingHole", f"H{i}", "M3", "MountingHole:MountingHole_3.2mm_M3", 160.02 + 15.24 * (i - 1), 317.5,
                {}, value_visible=False, ref_dx=-2.0, ref_dy=-3.5, in_bom=False)

    # ---- the LED strings --------------------------------------------------------------------------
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


def main() -> None:
    sh = build()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    text = sh.render("Seattle Link Live Tracker")
    with open(OUT, "w", encoding="utf8", newline="\n") as f:
        f.write(text)
    nsym = text.count("\n\t(symbol\n")
    print(f"wrote {os.path.normpath(OUT)}: {nsym} symbols, {len(sh.nets)} nets, {len(text) // 1024} KiB")

    # project symbol library (the XIAO) + library table so the project opens cleanly on any KiCad 9 install
    outdir = os.path.dirname(OUT)
    sym = xiao_symbol().replace("seattle-link-tracker:XIAO_ESP32S3", "XIAO_ESP32S3")
    with open(os.path.join(outdir, "seattle-link-tracker.kicad_sym"), "w", encoding="utf8", newline="\n") as f:
        f.write('(kicad_symbol_lib\n\t(version 20241209)\n\t(generator "kicad_symbol_editor")\n\t(generator_version "9.0")\n'
                + sym + ")\n")
    libs = ["Device", "LED", "74xGxx", "Connector", "Switch", "Connector_Generic", "Mechanical", "power", "Transistor_FET"]
    rows = "".join('  (lib (name "%s")(type "KiCad")(uri "${KICAD9_SYMBOL_DIR}/%s.kicad_sym")(options "")(descr ""))\n' % (n, n)
                   for n in libs)
    rows += '  (lib (name "seattle-link-tracker")(type "KiCad")(uri "${KIPRJMOD}/seattle-link-tracker.kicad_sym")(options "")(descr "Project symbols"))\n'
    with open(os.path.join(outdir, "sym-lib-table"), "w", encoding="utf8", newline="\n") as f:
        f.write("(sym_lib_table\n  (version 7)\n" + rows + ")\n")


if __name__ == "__main__":
    main()
