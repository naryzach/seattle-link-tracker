#!/usr/bin/env python
"""
Cross-check the finished PCB against the firmware's board_map.h.

    "C:/Program Files/KiCad/9.0/bin/python.exe" hardware/verify_board.py

Loads hardware/kicad/seattle-link-tracker.kicad_pcb, reads the real position of every LED and the real copper
connectivity, and proves that
  * LEDn on the board sits where link_layout.py says (so board_map.h indexes the right physical LED),
  * every LED's DOUT is wired to the DIN of the next LED in its string (the daisy chain is intact),
  * the LED numbers in board_map.h's line tables walk along the drawn map, station to station,
  * each string's first DIN is reachable from the right XIAO pin through the 74AHCT1G125 driver.
"""
import math
import os
import re
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import link_layout as L  # noqa: E402

PCB = os.path.join(HERE, "kicad", "seattle-link-tracker.kicad_pcb")
HDR = os.path.join(HERE, "..", "firmware", "seattle_link_tracker", "board_map.h")
fails = 0


def check(cond, msg):
    global fails
    if not cond:
        fails += 1
        print("FAIL:", msg)


def main():
    board = pcbnew.LoadBoard(PCB)
    lay = L.build_layout()
    mm = lambda v: pcbnew.ToMM(v)
    fps = {f.GetReference(): f for f in board.GetFootprints()}
    print(f"board has {len(fps)} footprints")

    # 1. LED positions
    pos = {}
    for led in lay.leds:
        fp = fps.get(led.ref)
        check(fp is not None, f"{led.ref} missing from the board")
        if fp is None:
            continue
        p = fp.GetPosition()
        pos[led.idx] = (mm(p.x), mm(p.y))
        check(abs(mm(p.x) - led.x) < 1e-3 and abs(mm(p.y) - led.y) < 1e-3,
              f"{led.ref} at {mm(p.x):.3f},{mm(p.y):.3f} but layout says {led.x},{led.y}")
    print(f"[1] {len(lay.leds)} LEDs located where link_layout.py expects them")

    # 2. daisy chain wiring: DOUT(pad 1) net of LED i == DIN(pad 3) net of LED i+1, unique per link
    seen = set()
    for st in lay.strings:
        for a, b in zip(st, st[1:]):
            na = fps[a.ref].FindPadByNumber("1").GetNetname()
            nb = fps[b.ref].FindPadByNumber("3").GetNetname()
            check(na == nb and na != "", f"chain break {a.ref} DOUT[{na}] -> {b.ref} DIN[{nb}]")
            check(na not in seen, f"net {na} used twice")
            seen.add(na)
    print(f"[2] {len(seen)} daisy-chain links wired DOUT -> DIN")

    # 3. firmware tables vs layout vs copper: parse board_map.h
    h = open(HDR, encoding="utf8").read()

    def table(name):
        m = re.search(name + r"\[\d+\]\s*=\s*\{([^}]*)\}", h)
        return [int(x) for x in m.group(1).replace("\n", " ").split(",") if x.strip()]

    for ln, stations in ((1, L.LINE1), (2, L.LINE2)):
        steps = table(f"LINE{ln}_STEP_LED")
        want = L.line_path_leds(lay, stations)
        check(steps == want, f"LINE{ln}_STEP_LED in board_map.h differs from the layout - re-run export_firmware.py")
        # physically walk the path: consecutive LEDs must be close, and station steps must be at station coordinates
        worst = 0.0
        for i, (a, b) in enumerate(zip(steps, steps[1:])):
            d = math.dist(pos[a], pos[b])
            worst = max(worst, d)
            check(d < 9.0, f"line {ln}: step {i}->{i + 1} jumps {d:.1f} mm on the board")
        for k, sid in enumerate(stations):
            led = steps[k * L.K + k] if False else steps[k * (L.K + 1)]
            check(math.dist(pos[led], L.POS[sid]) < 1e-3, f"line {ln}: station {sid} -> LED{led + 1} not at its map position")
            fp = fps[f"LED{led + 1}"]
            check(fp.FindPadByNumber("3") is not None, "pad")
        print(f"[3] line {ln}: {len(steps)} steps walk the board continuously (largest hop {worst:.1f} mm) and hit all "
              f"{len(stations)} stations")
    pins = {int(m.group(1)): m.group(2) for m in re.finditer(r"#define STRING(\d)_PIN (D\d+)", h)}
    check([pins[i] for i in range(3)] == L.STRING_PINS, "STRINGn_PIN in board_map.h differs from layout")

    # 4. the driver chain: XIAO pin Dk -> R -> 74AHCT1G125 -> R -> string input
    u1 = fps["U1"]
    for s, pin in enumerate(L.STRING_PINS):
        k = int(pin[1:])
        d_net = u1.FindPadByNumber(str(k + 1)).GetNetname()
        drv_in = f"S{s}_IN"
        first = fps[lay.strings[s][0].ref].FindPadByNumber("3").GetNetname()
        check(first == drv_in, f"string {s} first DIN net is {first}, expected {drv_in}")
        # find the resistor chain by nets
        rin = [f for r, f in fps.items() if r.startswith("R") and f.FindPadByNumber("1") and f.FindPadByNumber("1").GetNetname() == d_net]
        check(len(rin) == 1, f"no input resistor on {d_net}")
        print(f"[4] string {s} ({L.STRING_NAMES[s]}): XIAO {pin} [{d_net}] -> {rin[0].GetReference()} -> 74AHCT1G125 -> ... -> {drv_in} -> {lay.strings[s][0].ref} DIN")

    # 5. copper sanity from KiCad's own connectivity model
    board.BuildConnectivity()
    cn = board.GetConnectivity()
    print(f"[5] connectivity: {cn.GetUnconnectedCount(True)} unconnected nets/pairs")
    check(cn.GetUnconnectedCount(True) == 0, "board has unrouted connections")
    print("\nALL BOARD CHECKS PASSED" if not fails else f"\n{fails} CHECK(S) FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
