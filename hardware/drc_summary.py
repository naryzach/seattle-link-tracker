#!/usr/bin/env python
"""Run KiCad DRC on the generated board and print a compact summary.  Usage: python drc_summary.py [--examples N]"""
import collections, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PCB = os.path.join(HERE, "kicad", "seattle-link-tracker.kicad_pcb")
CLI = os.environ.get("KICAD_CLI", r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe")
n_ex = int(sys.argv[sys.argv.index("--examples") + 1]) if "--examples" in sys.argv else 2
parity = "--parity" in sys.argv
out = os.path.join(HERE, "reports", "drc.json")
cmd = [CLI, "pcb", "drc", "--severity-error", "--severity-warning", "--format", "json", "-o", out, PCB]
if parity:
    cmd.insert(3, "--schematic-parity")
subprocess.run(cmd, check=False, capture_output=True)
d = json.load(open(out, encoding="utf8"))
groups = collections.defaultdict(list)
for kind in ("violations", "unconnected_items", "schematic_parity"):
    for v in d.get(kind, []):
        groups[(kind, v["type"], v["severity"])].append(v)
for (kind, typ, sev), items in sorted(groups.items(), key=lambda kv: (-len(kv[1]))):
    print(f"{len(items):5d}  {sev:8s} {kind[:5]} {typ}")
    for v in items[:n_ex]:
        desc = "; ".join(f"{i['description']} @({i['pos']['x']:.2f},{i['pos']['y']:.2f})" for i in v["items"][:2])
        print(f"         {v['description']} :: {desc}")
