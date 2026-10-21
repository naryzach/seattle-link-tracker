# Design notes

Why the board and firmware look the way they do, how they were checked, and where the sharp edges are.

## The map

A *schematic* transit map, not a geographic one: the trunk (Lynnwood to Int'l District/Chinatown) and the 1 Line
south branch run down a straight spine, and the 2 Line leaves the junction eastward, crosses "Lake Washington" (the long
hop to South Bellevue) and turns north to Downtown Redmond. Station spacing is 12 mm, with two track LEDs between
stations (4 mm LED pitch), which gives each train three distinguishable positions per segment. All of it comes from
`hardware/link_layout.py`; changing `K` (track LEDs per segment) or `D` (station pitch) regenerates a consistent board
and firmware (re-run `build_all.ps1`; below about 11 mm pitch the LED cells no longer fit).

Station coordinates are the mean of the platform coordinates published through OneBusAway Puget Sound, fetched on
10 Oct 2026 (`tools/fetch_stations.py` re-fetches them).

## Hardware decisions

- **XIAO ESP32-S3 in sockets** rather than a bare ESP32 module: USB, Wi-Fi antenna, regulator and boot circuitry are
  already solved and certified, which matters for a board that costs real money to fabricate untested. The S3 has the
  RMT channels for three LED outputs.
- **Three LED strings, not one**: the junction has three arms, so a single daisy chain would need a long return wire. The
  three strings start at the junction (trunk and east) and at the south end (south), and each is driven by its own
  74AHCT1G125 buffer with a 330 ohm series resistor (3.3 V logic into 5 V LEDs is out of spec without the level shift).
  1 k series + 10 k pulldown on each driver input keep the LEDs dark while the ESP32 resets and prevent the 3.3 V pin
  from forcing current into an unpowered buffer when only USB is connected.
- **Pours instead of power traces**: +5 V is a copper pour on the top layer and GND is a pour on the bottom layer, with a
  via at every LED. Each LED's decoupling capacitor sits on the same side as its VDD pad, so it is tied to the 5 V pour
  with the shortest possible path. The data traces between LEDs cross the string in the gap between two LEDs, where the
  pour is not needed. A bottom-layer strap and the pour's connections around the map keep the east-arm pocket fed.
- **Corners**: the decoupling caps live on the VDD/DIN side of each LED, which is the *inside* of a right-hand turn. A
  second right turn in the 2 Line therefore had no room; the east arm is drawn with exactly one (left-hand) corner.
- **Long data runs on the bottom layer**: each driver output reaches its string through a via and a 0.25 mm trace on the
  bottom copper (99, 151 and 158 mm long), with the 330 ohm resistor at the source to damp reflections.
- **Power path**: barrel jack, 3 A PTC, then an AO3401A P-MOSFET (reverse-polarity protection: gate to GND, body diode
  blocks a reversed supply; tens of milliohms when on), then the 5 V pour. The XIAO takes 5 V through an SS14 so a USB cable and the
  supply can be connected at the same time and the LED rail never back-feeds the USB port (Seeed's recommended
  arrangement for powering the 5 V pin). With only USB connected the LEDs are off by design.
- **Silkscreen**: white map lines and rings under the LEDs, station names beside them, a legend, and a pin-1 dot at each
  LED. The libraries' own LED/cap outlines are removed because at 4 mm pitch they all touch each other.

## Firmware decisions

- **No protobuf library**: the feed is protobuf, but only eight fields matter. `gtfs_rt.h` decodes them straight from the
  TLS stream one entity at a time (a few hundred bytes of RAM, however many buses the feed contains) and rejects
  truncated downloads (the test replays one).
- **GTFS-realtime, not the REST API**: the `.pb` endpoint was reachable with the public key during development, while the
  JSON REST endpoints were rate limited; it is also far smaller than the JSON.
- **Direction without a direction field**: see [FIRMWARE.md](FIRMWARE.md#how-a-train-is-placed-and-drawn). The trip id gives
  an immediate hint, measured movement is ground truth.
- **Rendering**: heads are a one-LED-wide triangle so a train *glides* between LEDs; the tail is a short fade behind it
  (a Saturday afternoon already had 17 trains on the 79 LED steps of the 1 Line, so a long tail turns into a solid bar). Gamma 2.0, a master
  brightness, and a current limiter based on ~20 mA per colour channel.
- **Host-testable core**: `gtfs_rt.h`, `tracker.h`, `demo.h` have no Arduino dependencies, so the same files run in the
  PC test against real captures.

## How it was checked

| Check | Result |
|---|---|
| KiCad 9.0.4 DRC (`kicad-cli pcb drc`, all severities) | 0 violations, 0 unconnected, 0 footprint errors |
| DRC with `--schematic-parity` | 0 mismatches (references, values, footprints, pad nets) |
| Schematic ERC | 0 errors; 3 warnings (embedded copy of `74AHCT1G125` differs from the library's inherited symbol) |
| `verify_board.py` | LED positions, all 112 chain links, both line step tables, driver chains, connectivity |
| Gerber / drill / BOM / placement export | via `kicad-cli`, `hardware/fab/` |
| Tracker + decoder vs real captures | `firmware/test/run_tests.ps1`: all checks pass on a Saturday and a Monday capture |
| Sketch vs the real ESP32 core | compiles for `esp32:esp32:XIAO_ESP32S3` (core 3.3.12, 11 % flash, 12 % RAM, no warnings with `--warnings all`) |

## Known limitations and open questions

- **Nothing has been built.** First article risks: LED pad orientation (see BUILD_GUIDE), the XIAO footprint fit, the barrel
  jack pin assignment, solder-mask/silk details, whether the 5 V pour carries the current comfortably (it should: wide
  pours, ~0.5 mohm per square, but not measured).
- The shared `TEST` key is rate limited and could be withdrawn; use your own key (in `secrets.h`).
- Trip-id direction numbering was observed on a Saturday and a Monday only; the movement check is the safety net.
- Link vehicles standing at the same spot (or two lines on the trunk) mix colours; two trains in the same LED step look
  like one brighter dot.
- At the terminals a train reverses: it keeps its position, the tail flips when its new trip's movement is measured.
- Sounder, ST Express and Tacoma Link are filtered out. Adding the T Line or the Seattle streetcars means extending
  `link_layout.py` (new strings/lines), `export_firmware.py` and the route handling in `tracker.h`.
- When the system changes (new stations, new lines such as the planned extensions), update the station table, re-run
  `build_all.ps1`, and order a new board; the firmware tables always regenerate from the layout.
