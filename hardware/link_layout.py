"""
Seattle Link Live Tracker - single source of truth for the map.

Everything that has to agree between the circuit board and the firmware lives here:
which stations exist, how the lines connect, where every LED sits on the board, and
the order the LEDs are daisy-chained.  `build_board.py` turns this into a KiCad PCB and
`export_firmware.py` turns the very same data into `board_map.h`, so the LED numbers the
firmware lights can never drift away from the LEDs that were actually placed on the PCB.

Board coordinates are millimetres, +x = east, +y = south (KiCad convention), and the
origin is the International District/Chinatown junction station.

Network (verified against Sound Transit's live feed, October 2026):
    1 Line  Lynnwood City Center -> ... -> Int'l Dist/Chinatown -> ... -> Federal Way Downtown
    2 Line  Lynnwood City Center -> ... -> Int'l Dist/Chinatown -> Judkins Park -> ... -> Downtown Redmond
Both lines share the trunk Lynnwood..Int'l Dist/Chinatown (14 stations, incl. the new Pinehurst infill).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# ----------------------------------------------------------------------------------------------
# Tunables (changing these regenerates a consistent board + firmware)
# ----------------------------------------------------------------------------------------------
D = 12.0          # default station pitch along a branch, mm
K = 2             # track LEDs between two neighbouring stations (train "resolution")
LED_PITCH_MIN = 3.6   # sanity floor for LED spacing, mm (cell geometry needs ~3.6)

# ----------------------------------------------------------------------------------------------
# Stations.  lat/lon = mean of the platform coordinates published by Sound Transit
# (OneBusAway Puget Sound `stops-for-route`, fetched 2026-10-10).
# ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    lat: float
    lon: float


_S = [
    # id,   name,                       lat,      lon
    ("LYN", "Lynnwood City Center", 47.81564, -122.29473),
    ("MLT", "Mountlake Terrace", 47.78500, -122.31478),
    ("SHN", "Shoreline North/185th", 47.76409, -122.32289),
    ("SHS", "Shoreline South/148th", 47.73613, -122.32524),
    ("PIN", "Pinehurst", 47.72405, -122.32383),
    ("NOR", "Northgate", 47.70304, -122.32828),
    ("ROO", "Roosevelt", 47.67659, -122.31598),
    ("UDI", "U District", 47.66031, -122.31413),
    ("UWA", "University of Washington", 47.64983, -122.30377),
    ("CAP", "Capitol Hill", 47.61959, -122.32021),
    ("WES", "Westlake", 47.61160, -122.33666),
    ("SYM", "Symphony", 47.60775, -122.33596),
    ("PIO", "Pioneer Square", 47.60267, -122.33132),
    ("IDS", "Int'l District/Chinatown", 47.59805, -122.32802),
    # --- 1 Line south of the junction
    ("STA", "Stadium", 47.59205, -122.32717),
    ("SOD", "SODO", 47.58130, -122.32741),
    ("BEA", "Beacon Hill", 47.57940, -122.31134),
    ("MTB", "Mount Baker", 47.57672, -122.29780),
    ("COL", "Columbia City", 47.55965, -122.29264),
    ("OTH", "Othello", 47.53802, -122.28158),
    ("RAI", "Rainier Beach", 47.52261, -122.27934),
    ("TUK", "Tukwila Int'l Blvd", 47.46410, -122.28820),
    ("SEA", "SeaTac/Airport", 47.44501, -122.29686),
    ("ANG", "Angle Lake", 47.42258, -122.29780),
    ("KDM", "Kent Des Moines", 47.38954, -122.29440),
    ("STL", "Star Lake", 47.35932, -122.29742),
    ("FWD", "Federal Way Downtown", 47.31622, -122.30364),
    # --- 2 Line east of the junction
    ("JUD", "Judkins Park", 47.59030, -122.30430),
    ("MER", "Mercer Island", 47.58821, -122.23326),
    ("SBE", "South Bellevue", 47.58657, -122.19040),
    ("EMA", "East Main", 47.60806, -122.19115),
    ("BDT", "Bellevue Downtown", 47.61523, -122.19192),
    ("WIL", "Wilburton", 47.61807, -122.18375),
    ("SPR", "Spring District", 47.62377, -122.17857),
    ("BEL", "BelRed", 47.62445, -122.16579),
    ("OVL", "Overlake Village", 47.63639, -122.13880),
    ("RTE", "Redmond Technology", 47.64481, -122.13361),
    ("MAR", "Marymoor Village", 47.66727, -122.10976),
    ("DRE", "Downtown Redmond", 47.67163, -122.11841),
]
STATIONS: dict[str, Station] = {s[0]: Station(*s) for s in _S}

# Station order along each branch (north/west -> south/east)
TRUNK = ["LYN", "MLT", "SHN", "SHS", "PIN", "NOR", "ROO", "UDI", "UWA", "CAP", "WES", "SYM", "PIO", "IDS"]
SOUTH = ["STA", "SOD", "BEA", "MTB", "COL", "OTH", "RAI", "TUK", "SEA", "ANG", "KDM", "STL", "FWD"]
EAST = ["JUD", "MER", "SBE", "EMA", "BDT", "WIL", "SPR", "BEL", "OVL", "RTE", "MAR", "DRE"]

LINE1 = TRUNK + SOUTH          # 27 stations, index 0 = Lynnwood
LINE2 = TRUNK + EAST           # 26 stations, index 0 = Lynnwood

LINE_INFO = {
    1: dict(name="1 Line", route_id="100479", rgb=(61, 174, 43), terminals=("Lynnwood City Center", "Federal Way Downtown")),
    2: dict(name="2 Line", route_id="2LINE", rgb=(0, 160, 223), terminals=("Lynnwood City Center", "Downtown Redmond")),
}

# ----------------------------------------------------------------------------------------------
# Board geometry: where each station sits (mm).  A schematic transit-map layout.
# ----------------------------------------------------------------------------------------------
POS: dict[str, tuple[float, float]] = {}
for _i, _sid in enumerate(reversed(TRUNK)):                # IDS at (0,0), Lynnwood at y = -156
    POS[_sid] = (0.0, -D * _i)
for _j, _sid in enumerate(SOUTH, start=1):                 # Federal Way at y = +156
    POS[_sid] = (0.0, D * _j)
POS.update({
    # Judkins Park sits further out: leaves room for the junction's decoupling caps.
    "JUD": (24.0, 0.0),
    "MER": (36.0, 0.0),
    "SBE": (60.0, 0.0),        # long hop = the I-90 / Lake Washington crossing; the only corner (a left turn)
})
for _k, _sid in enumerate(EAST[3:], start=1):      # EMA .. DRE run straight north from South Bellevue
    POS[_sid] = (60.0, -D * _k)


def unit(dx: float, dy: float) -> tuple[float, float]:
    n = math.hypot(dx, dy)
    return (dx / n, dy / n)


# ----------------------------------------------------------------------------------------------
# LED model
# ----------------------------------------------------------------------------------------------
@dataclass
class Led:
    idx: int                      # global chain number (firmware LED index)
    string: int                   # 0 = trunk, 1 = south, 2 = east   (one MCU data pin each)
    pos_in_string: int
    kind: str                     # "station" or "track"
    x: float
    y: float
    station: str | None = None    # station id for station LEDs
    seg: tuple[str, str] | None = None   # (from, to) station ids for track LEDs
    frac: float = 0.0             # fraction along seg (0..1) for track LEDs
    flow: tuple[float, float] = (0.0, -1.0)   # unit vector: direction data flows
    ref: str = ""


STRING_NAMES = ["trunk", "south", "east"]
STRING_PINS = ["D1", "D2", "D0"]   # XIAO pin driving each string (trunk, south, east); chosen so the long data traces never cross


def _segment_tracks(a: str, b: str) -> list[tuple[float, float, float]]:
    """K evenly spaced (x, y, frac) points on the straight segment a->b (excluding the ends)."""
    ax, ay = POS[a]
    bx, by = POS[b]
    return [(ax + (bx - ax) * j / (K + 1), ay + (by - ay) * j / (K + 1), j / (K + 1)) for j in range(1, K + 1)]


def _chain(stations_in_flow_order: list[str], first_segment_from: str | None = None,
           lead_tracks: tuple[str, str] | None = None, trail_tracks: tuple[str, str] | None = None
           ) -> list[tuple]:
    """Ordered list of ('S', sid) / ('T', a, b, x, y, frac) nodes for one string.

    stations_in_flow_order: stations the data visits, in order.
    lead_tracks:  (a, b) -> track LEDs of segment a->b emitted *before* the first station (a is the junction).
    trail_tracks: (a, b) -> track LEDs of segment a->b emitted *after* the last station (a = last station).
    """
    nodes: list[tuple] = []
    if lead_tracks:
        a, b = lead_tracks
        for x, y, f in _segment_tracks(a, b):
            nodes.append(("T", a, b, x, y, f))
    for n, sid in enumerate(stations_in_flow_order):
        nodes.append(("S", sid))
        if n + 1 < len(stations_in_flow_order):
            a, b = sid, stations_in_flow_order[n + 1]
            for x, y, f in _segment_tracks(a, b):
                nodes.append(("T", a, b, x, y, f))
    if trail_tracks:
        a, b = trail_tracks
        for x, y, f in _segment_tracks(a, b):
            nodes.append(("T", a, b, x, y, f))
    return nodes


def _build_strings() -> list[list[tuple]]:
    # String 0 - trunk: starts at the junction LED, flows north (up) to Lynnwood.
    trunk_flow = list(reversed(TRUNK))                 # IDS, PIO, ..., LYN
    s0 = _chain(trunk_flow)
    # String 1 - south: starts at Federal Way (bottom), flows north to the junction; its last
    #            two LEDs are the track LEDs of the Stadium -> Int'l District segment.
    south_flow = list(reversed(SOUTH))                 # FWD, STL, ..., STA
    s1 = _chain(south_flow, trail_tracks=("STA", "IDS"))
    # String 2 - east: starts just east of the junction, flows east/north to Downtown Redmond.
    s2 = _chain(EAST, lead_tracks=("IDS", "JUD"))
    return [s0, s1, s2]


@dataclass
class Layout:
    leds: list[Led]
    strings: list[list[Led]]
    station_led: dict[str, int]                    # station id -> global LED idx
    track_leds: dict[tuple[str, str], list[int]]   # (a,b) in path order -> K LED idx ordered a->b
    segments: list[tuple[str, str]]                # every drawn segment (a, b)


def build_layout() -> Layout:
    raw = _build_strings()
    leds: list[Led] = []
    strings: list[list[Led]] = []
    station_led: dict[str, int] = {}
    track_leds: dict[tuple[str, str], list[int]] = {}
    segs: list[tuple[str, str]] = []
    idx = 0
    for s_no, nodes in enumerate(raw):
        s_leds: list[Led] = []
        for p, node in enumerate(nodes):
            if node[0] == "S":
                x, y = POS[node[1]]
                led = Led(idx, s_no, p, "station", x, y, station=node[1])
                station_led[node[1]] = idx
            else:
                _, a, b, x, y, f = node
                led = Led(idx, s_no, p, "track", x, y, seg=(a, b), frac=f)
            led.ref = f"LED{idx + 1}"
            s_leds.append(led)
            leds.append(led)
            idx += 1
        # flow vectors: toward the next LED in the string (last LED keeps the previous direction)
        for i, led in enumerate(s_leds):
            if i + 1 < len(s_leds):
                nxt = s_leds[i + 1]
                dx, dy = nxt.x - led.x, nxt.y - led.y
            else:
                prv = s_leds[i - 1]
                dx, dy = led.x - prv.x, led.y - prv.y
            led.flow = unit(dx, dy)
        strings.append(s_leds)

    # index track LEDs by directed segment as the *line paths* will walk them (north->south / west->east)
    def register(a: str, b: str) -> None:
        mine = [l for l in leds if l.kind == "track" and l.seg in ((a, b), (b, a))]
        mine.sort(key=lambda l: (l.frac if l.seg == (a, b) else 1 - l.frac))
        track_leds[(a, b)] = [l.idx for l in mine]
        segs.append((a, b))

    for path in (TRUNK, ["IDS"] + SOUTH, ["IDS"] + EAST):
        for a, b in zip(path, path[1:]):
            register(a, b)
    lay = Layout(leds, strings, station_led, track_leds, segs)
    # sanity: spacing and counts
    for st in strings:
        for a, b in zip(st, st[1:]):
            d = math.hypot(a.x - b.x, a.y - b.y)
            assert d >= LED_PITCH_MIN - 1e-6, f"LEDs {a.ref}-{b.ref} only {d:.2f} mm apart"
    for key, ids in track_leds.items():
        assert len(ids) == K, (key, ids)
    return lay


def line_path_leds(lay: Layout, stations: list[str]) -> list[int]:
    """Global LED index for every 'step' along a line: station, K tracks, station, K tracks, ..."""
    steps: list[int] = []
    for n, sid in enumerate(stations):
        steps.append(lay.station_led[sid])
        if n + 1 < len(stations):
            steps.extend(lay.track_leds[(sid, stations[n + 1])])
    return steps


# ----------------------------------------------------------------------------------------------
# Silkscreen labels: (station id) -> (anchor x, anchor y, angle deg, horizontal justify)
# ----------------------------------------------------------------------------------------------
def label_spec(sid: str) -> tuple[float, float, float, str]:
    x, y = POS[sid]
    if sid in TRUNK or sid in SOUTH:
        return (x - 6.0, y, 0.0, "right")              # west of the vertical spine
    if sid in ("JUD", "MER"):
        return (x, y - 5.0, 90.0, "left")              # above the first east run, reads upward
    if sid == "SBE":
        return (x, y + 9.0, 270.0, "left")             # below the corner, reads downward
    return (x - 6.0, y, 0.0, "right")                  # EMA..DRE: west of the north-going leg


def board_bounds() -> tuple[float, float, float, float]:
    """Outer board rectangle (x0, y0, x1, y1) in mm."""
    return (-42.0, -172.0, 112.0, 172.0)


if __name__ == "__main__":
    lay = build_layout()
    print(f"{len(lay.leds)} LEDs in {len(lay.strings)} strings:",
          [len(s) for s in lay.strings])
    print("line 1 path steps:", len(line_path_leds(lay, LINE1)), " line 2:", len(line_path_leds(lay, LINE2)))
    for s in lay.strings:
        print(STRING_NAMES[s[0].string], "first:", s[0].ref, (s[0].x, s[0].y), "last:", s[-1].ref, (s[-1].x, s[-1].y))
