#!/usr/bin/env python
"""
Export manufacturing files from the generated board using KiCad's command line tool.

    python hardware/export_fab.py

Creates hardware/fab/:
  seattle-link-tracker_gerbers.zip   Gerbers + Excellon drill (upload to JLCPCB / PCBWay / OSH Park ...)
  bom.csv                            grouped bill of materials with suggested parts (original manifest preserved)
  jlcpcb_bom.csv                     JLCPCB-formatted turnkey BOM with exact LCSC part numbers
  pcbway_bom.csv                     PCBWay-formatted turnkey BOM with exact MPNs
  positions_smd.csv                  pick-and-place (raw KiCad format)
  jlcpcb_cpl.csv                     JLCPCB pick-and-place (with rotation offsets for tape-and-reel standard)
  pcbway_cpl.csv                     PCBWay pick-and-place format
"""
from __future__ import annotations

import csv
import glob
import os
import shutil
import subprocess
import sys
import zipfile
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
CLI = os.environ.get("KICAD_CLI", r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe")
KDIR = os.path.join(HERE, "kicad")
PCB = os.path.join(KDIR, "seattle-link-tracker.kicad_pcb")
SCH = os.path.join(KDIR, "seattle-link-tracker.kicad_sch")
FAB = os.path.join(HERE, "fab")


def run(*args):
    r = subprocess.run([CLI, *args], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit(f"kicad-cli failed: {' '.join(args[:3])}")
    return r.stdout


# Original suggested parts manifest
SUGGEST = {
    ("SK6812MINI", "LED_SK6812MINI_PLCC4_3.5x3.5mm_P1.75mm"):
        "SK6812MINI 3535 RGB LED (plain SK6812MINI, pad pattern per KiCad footprint) - NOT the '-E' variant",
    ("100nF", "C_0603_1608Metric"): "100 nF 16 V+ X7R 0603 (e.g. Yageo CC0603KRX7R9BB104)",
    ("1k", "R_0603_1608Metric"): "1 kOhm 1% 0603 (e.g. Yageo RC0603FR-071KL)",
    ("10k", "R_0603_1608Metric"): "10 kOhm 1% 0603 (e.g. Yageo RC0603FR-0710KL)",
    ("330", "R_0603_1608Metric"): "330 Ohm 1% 0603 (e.g. Yageo RC0603FR-07330RL)",
    ("74AHCT1G125", "SOT-23-5"): "SN74AHCT1G125DBVR (TI) or equivalent 74AHCT1G125 in SOT-23-5",
    ("AO3401A", "SOT-23"): "AO3401A P-channel MOSFET, SOT-23 (any P-FET with Rds(on) < 100 mOhm at Vgs -4.5 V, Vds <= -12 V)",
    ("SS14", "D_SMA"): "SS14 1 A / 40 V Schottky, SMA (or SS34)",
    ("PTC 3A hold", "Fuse_1812_4532Metric"): "1812 resettable fuse (PTC), hold >= 3 A, rated >= 6 V",
    ("1000uF 10V", "CP_Radial_D8.0mm_P3.50mm"): "1000 uF 10 V (or 16 V) aluminium electrolytic, 8 mm diameter, 3.5 mm lead pitch",
    ("DC 5V 3A", "BarrelJack_Horizontal"): "DC-005 / PJ-002A style 5.5 x 2.1 mm barrel jack, PCB horizontal",
    ("MODE", "SW_PUSH_6mm"): "6 x 6 mm tactile switch, through-hole",
    ("I2C", "PinSocket_1x04_P2.54mm_Vertical"): "1x4 2.54 mm female header (optional - only for an I2C OLED/sensor)",
    ("XIAO ESP32-S3", "XIAO_Socket_2x7_P2.54mm"):
        "Seeed Studio XIAO ESP32-S3 + two 1x7 2.54 mm female headers (or solder the module directly)",
}

# Turnkey parts definitions for automated SMT assembly
FAB_PARTS = {
    ("SK6812MINI", "LED_SK6812MINI_PLCC4_3.5x3.5mm_P1.75mm"): {
        "comment": "SK6812mini-012",
        "lcsc": "C2886570",
        "mfr": "OPSCO",
        "mpn": "SK6812mini-012",
        "package": "3535",
        "type": "SMD",
    },
    ("100nF", "C_0603_1608Metric"): {
        "comment": "100nF 50V X7R 0603",
        "lcsc": "C14663",
        "mfr": "Yageo",
        "mpn": "CC0603KRX7R9BB104",
        "package": "0603",
        "type": "SMD",
    },
    ("1k", "R_0603_1608Metric"): {
        "comment": "1k 1% 0603",
        "lcsc": "C21190",
        "mfr": "Yageo",
        "mpn": "RC0603FR-071KL",
        "package": "0603",
        "type": "SMD",
    },
    ("10k", "R_0603_1608Metric"): {
        "comment": "10k 1% 0603",
        "lcsc": "C25804",
        "mfr": "Yageo",
        "mpn": "RC0603FR-0710KL",
        "package": "0603",
        "type": "SMD",
    },
    ("330", "R_0603_1608Metric"): {
        "comment": "330R 1% 0603",
        "lcsc": "C23138",
        "mfr": "UNI-ROYAL",
        "mpn": "0603WAF3300T5E",
        "package": "0603",
        "type": "SMD",
    },
    ("74AHCT1G125", "SOT-23-5"): {
        "comment": "SN74AHCT1G125DBVR",
        "lcsc": "C7484",
        "mfr": "Texas Instruments",
        "mpn": "SN74AHCT1G125DBVR",
        "package": "SOT-23-5",
        "type": "SMD",
    },
    ("AO3401A", "SOT-23"): {
        "comment": "AO3401A P-MOSFET",
        "lcsc": "C15127",
        "mfr": "Alpha & Omega",
        "mpn": "AO3401A",
        "package": "SOT-23",
        "type": "SMD",
    },
    ("SS14", "D_SMA"): {
        "comment": "SS14 Schottky 1A 40V",
        "lcsc": "C2480",
        "mfr": "MDD",
        "mpn": "SS14",
        "package": "SMA",
        "type": "SMD",
    },
    ("PTC 3A hold", "Fuse_1812_4532Metric"): {
        "comment": "1812 PTC Fuse 3A",
        "lcsc": "C21004",
        "mfr": "RUILON",
        "mpn": "SMD1812P300TF",
        "package": "1812",
        "type": "SMD",
    },
    # Hand-soldered THT parts
    ("1000uF 10V", "CP_Radial_D8.0mm_P3.50mm"): {
        "comment": "1000uF 10V Radial Electrolytic",
        "lcsc": "",
        "mfr": "Rubycon",
        "mpn": "10YXG1000MEFC8X11.5",
        "package": "Radial D8mm P3.5mm",
        "type": "THT",
    },
    ("DC 5V 3A", "BarrelJack_Horizontal"): {
        "comment": "DC Barrel Jack 5.5x2.1mm (THT)",
        "lcsc": "",
        "mfr": "CUI Devices",
        "mpn": "PJ-002A",
        "package": "BarrelJack_Horizontal",
        "type": "THT",
    },
    ("MODE", "SW_PUSH_6mm"): {
        "comment": "6x6mm Tactile Switch (THT)",
        "lcsc": "",
        "mfr": "Omron",
        "mpn": "B3F-1000",
        "package": "SW_PUSH_6mm",
        "type": "THT",
    },
    ("I2C", "PinSocket_1x04_P2.54mm_Vertical"): {
        "comment": "1x4 2.54mm Female Header (THT)",
        "lcsc": "",
        "mfr": "Generic",
        "mpn": "PinSocket_1x04",
        "package": "1x4 2.54mm",
        "type": "THT",
    },
    ("XIAO ESP32-S3", "XIAO_Socket_2x7_P2.54mm"): {
        "comment": "Seeed XIAO ESP32-S3 Sockets (THT)",
        "lcsc": "",
        "mfr": "Seeed Studio",
        "mpn": "102010542",
        "package": "2x7 2.54mm",
        "type": "THT",
    },
}

# Per-package rotation adjustments for JLCPCB tape-and-reel pickup
JLCPCB_ROT_OFFSETS = {
    "SOT-23": 180.0,
    "SOT-23-5": 180.0,
    "D_SMA": 180.0,
}


def get_rot_offset(ref: str, footprint: str) -> float:
    for fp_sub, off in JLCPCB_ROT_OFFSETS.items():
        if fp_sub in footprint:
            return off
    return 0.0


def main() -> None:
    os.makedirs(FAB, exist_ok=True)
    gdir = os.path.join(FAB, "gerbers")
    shutil.rmtree(gdir, ignore_errors=True)
    os.makedirs(gdir)
    layers = "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"
    run("pcb", "export", "gerbers", "--layers", layers, "--subtract-soldermask", "--no-protel-ext", "-o", gdir + os.sep, PCB)
    run("pcb", "export", "drill", "--format", "excellon", "--drill-origin", "absolute", "--excellon-units", "mm",
        "--generate-map", "--map-format", "gerberx2", "-o", gdir + os.sep, PCB)
    zpath = os.path.join(FAB, "seattle-link-tracker_gerbers.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(glob.glob(os.path.join(gdir, "*"))):
            z.write(f, os.path.basename(f))
    print("gerber files:", ", ".join(sorted(os.path.basename(f) for f in glob.glob(os.path.join(gdir, "*")))))
    print("wrote", zpath)

    # ---- placement ------------------------------------------------------------------------------
    pos = os.path.join(FAB, "positions_smd.csv")
    run("pcb", "export", "pos", "--format", "csv", "--units", "mm", "--smd-only", "--exclude-dnp", "-o", pos, PCB)
    rows = list(csv.DictReader(open(pos, encoding="utf8")))

    # JLCPCB CPL
    with open(os.path.join(FAB, "jlcpcb_cpl.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for r in rows:
            orig_rot = float(r["Rot"])
            offset = get_rot_offset(r["Ref"], r["Package"])
            jlc_rot = (orig_rot + offset) % 360.0
            w.writerow([r["Ref"], r["PosX"] + "mm", r["PosY"] + "mm", "Top" if r["Side"] == "top" else "Bottom", f"{jlc_rot:.2f}"])

    # PCBWay CPL
    with open(os.path.join(FAB, "pcbway_cpl.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Centroid X(mm)", "Centroid Y(mm)", "Rotation", "Layer", "Footprint"])
        for r in rows:
            w.writerow([r["Ref"], r["PosX"], r["PosY"], r["Rot"], "Top" if r["Side"] == "top" else "Bottom", r["Package"]])

    print(f"wrote positions_smd.csv, jlcpcb_cpl.csv, and pcbway_cpl.csv ({len(rows)} SMD parts)")

    # ---- BOM (from the schematic, grouped) ---------------------------------------------------------
    raw = os.path.join(FAB, "_bom_raw.csv")
    run("sch", "export", "bom", "--fields", "Reference,Value,Footprint,${QUANTITY}", "--labels", "Refs,Value,Footprint,Qty",
        "--group-by", "Value,Footprint", "--ref-range-delimiter", "", "-o", raw, SCH)
    groups = []
    for r in csv.DictReader(open(raw, encoding="utf8")):
        fp = r["Footprint"].split(":")[-1]
        groups.append((r["Refs"].replace(" ", ""), r["Value"], fp, r["Qty"]))
    if os.path.exists(raw):
        os.remove(raw)

    # merge decoupling caps C1..C115 and the like by (value, footprint) regardless of how KiCad split them
    merged: dict[tuple[str, str], list] = defaultdict(lambda: [[], 0])
    for refs, val, fp, qty in groups:
        merged[(val, fp)][0].extend(x for x in refs.split(",") if x)
        merged[(val, fp)][1] += int(qty)

    # 1. Original bom.csv (preserved exact layout)
    with open(os.path.join(FAB, "bom.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Qty", "Value", "Footprint", "Designators", "Suggested part"])
        for (val, fp), (refs, qty) in sorted(merged.items(), key=lambda kv: kv[1][0][0]):
            w.writerow([qty, val, fp, " ".join(refs), SUGGEST.get((val, fp), "")])

    # 2. Turnkey JLCPCB BOM (with LCSC Part Numbers, SMD only for SMT assembly)
    with open(os.path.join(FAB, "jlcpcb_bom.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (val, fp), (refs, qty) in sorted(merged.items(), key=lambda kv: kv[1][0][0]):
            meta = FAB_PARTS.get((val, fp), {})
            # Only include SMD components so JLCPCB SMT doesn't error on missing THT CPL entries
            if meta.get("type") != "SMD":
                continue
            comment = meta.get("comment", val)
            lcsc = meta.get("lcsc", "")
            w.writerow([comment, ",".join(refs), fp, lcsc])

    # 3. Turnkey PCBWay BOM
    with open(os.path.join(FAB, "pcbway_bom.csv"), "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["Item #", "Designator", "Qty", "Value", "Footprint", "Manufacturer", "Part Number", "Description"])
        item_no = 1
        for (val, fp), (refs, qty) in sorted(merged.items(), key=lambda kv: kv[1][0][0]):
            meta = FAB_PARTS.get((val, fp), {})
            mfr = meta.get("mfr", "")
            mpn = meta.get("mpn", "")
            desc = meta.get("comment", val)
            w.writerow([item_no, ",".join(refs), qty, val, fp, mfr, mpn, desc])
            item_no += 1

    print("wrote bom.csv, jlcpcb_bom.csv, and pcbway_bom.csv")


if __name__ == "__main__":
    main()
