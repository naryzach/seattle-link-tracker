# Seattle Link Live Tracker

A wall-mountable circuit board that is a **live map of Seattle's Link light rail**. Every station has an LED, two more
LEDs sit between each pair of stations, and the board lights a **moving dot for every 1 Line (green) and 2 Line (blue)
train, with a fading tail that trails behind it** so you can see which way each train is going. An ESP32 fetches Sound
Transit's real-time vehicle feed over Wi-Fi every ~20 seconds.

![What the lit board looks like, drawn from real Link data captured Saturday 10 Oct 2026](docs/img/preview_real_data.png)

*Above: the tracker's actual output for a real feed capture (not an artist's impression). Green = 1 Line, blue = 2 Line
(cyan where both share the trunk). The drawing is a simulation of the LEDs; no physical board has been built yet.*

| | |
|---|---|
| **Network** | 1 Line (Lynnwood City Center - Federal Way Downtown) and 2 Line (Lynnwood City Center - Downtown Redmond), 39 stations incl. the new Pinehurst infill station (opened 30 Sep 2026) and the 2 Line cross-lake connection (opened 28 Mar 2026) |
| **Board** | 154 x 344 mm, 2 layers, 115 SK6812MINI RGB LEDs (39 stations + 76 track LEDs), schematic transit-map layout with the station names in silkscreen |
| **Controller** | Seeed XIAO ESP32-S3 in sockets (Wi-Fi + USB-C), three 3.3 V to 5 V data drivers, 5 V / 3 A barrel-jack supply with fuse and reverse-polarity protection |
| **Firmware** | Arduino sketch for the ESP32-S3: streaming GTFS-realtime decoder, direction detection, smooth gliding animation, demo mode, power limiter |

## What is in this folder

| Path | What |
|---|---|
| `hardware/kicad/` | **The circuit board**: `seattle-link-tracker.kicad_pcb` (open `.kicad_pro` in KiCad 9), schematic `.kicad_sch`, project libraries |
| `hardware/fab/` | **Ready to order**: `seattle-link-tracker_gerbers.zip`, `bom.csv`, `jlcpcb_cpl.csv` (pick-and-place) |
| `firmware/seattle_link_tracker/` | **The Arduino sketch** (open `seattle_link_tracker.ino`; settings in `config.h`, Wi-Fi + API key in `secrets.h`) |
| `docs/` | `BUILD_GUIDE.md` (order, assemble, bring up), `FIRMWARE.md`, `DESIGN_NOTES.md`, `LED_MAP.md`, pictures |
| `hardware/*.py`, `build_all.ps1` | The generators: the board is **produced by script** from one map description, `link_layout.py` |
| `firmware/test/`, `tools/`, `samples/` | Host-side tests that replay real Link feed captures; helper tools; the captures themselves |

## Quick start

1. **Order the PCB** - upload `hardware/fab/seattle-link-tracker_gerbers.zip` (2 layers, 1.6 mm; a **black or dark
   solder mask with white silkscreen** makes the map and the lights pop). Parts list: `hardware/fab/bom.csv`.
   Details and assembly order: [docs/BUILD_GUIDE.md](docs/BUILD_GUIDE.md).
2. **Solder** the 115 LEDs and their 0603 capacitors (hand/hot air, or let an assembly service do the SMD parts), then the
   controller section and connectors. Test the first few LEDs before soldering the rest.
3. **Flash**: Arduino IDE -> board package *esp32 by Espressif* (3.x) + library *Adafruit NeoPixel*, board
   **XIAO_ESP32S3**. Put your Wi-Fi name/password in `firmware/seattle_link_tracker/secrets.h` (copy
   `secrets.example.h`; this file is git-ignored and also holds your API key), then upload. With no Wi-Fi set the board
   runs a built-in **demo** with simulated trains - the quickest way to see it work.
4. **API key**: free but not instant - email `oba_api_key@soundtransit.org`. Put it in `secrets.h` as `OBA_API_KEY`. Without
   one the firmware falls back to the shared `TEST` key, which is rate limited. See [docs/FIRMWARE.md](docs/FIRMWARE.md).

Button on the board: short press = brightness, long press = live / demo.

## The board

| Top (KiCad 3D render; LED bodies are not in the render) | Controller area | Junction and the cross-lake 2 Line |
|---|---|---|
| ![top](docs/img/pcb_top.png) | ![controller](docs/img/pcb_controller_closeup.png) | ![junction](docs/img/pcb_junction_closeup.png) |

Schematic: `hardware/kicad/seattle-link-tracker.kicad_sch` (controller on the left, a grid of the 115 LED cells on the
right). Every LED is documented in [docs/LED_MAP.md](docs/LED_MAP.md).

## How it works

```
Sound Transit feed ──Wi-Fi──> ESP32-S3 ──3 data lines──> 115 LEDs
(vehicle id, route, trip,      1. decode protobuf stream (gtfs_rt.h)
 latitude/longitude)           2. project each GPS fix onto its line  → "35% of the way from Westlake to Symphony"
                               3. direction = trip-id hint, confirmed/overridden by movement between fixes
                               4. extrapolate + smooth, draw head and tail on the LED chain (tracker.h)
```

The board has three LED strings so no data line has to run the length of the map twice: **trunk** (Int'l
District/Chinatown north to Lynnwood, 40 LEDs), **south** (Federal Way up to Stadium, 39) and **east** (Judkins Park to
Downtown Redmond, 36). `board_map.h` - the table that tells the firmware which LED is which - is generated from the same
file that places the LEDs on the PCB, and `hardware/verify_board.py` checks the finished board against it.

## What has and has not been verified

**Verified here, by running the tools**

- KiCad 9 design-rule check of the PCB: **0 violations, 0 unconnected items**; PCB-vs-schematic parity: **0 issues**;
  schematic ERC: 0 errors (3 harmless library-copy warnings). Reports in `hardware/reports/`.
- `hardware/verify_board.py`: all 115 LEDs sit where the map says, all 112 daisy-chain links are wired DOUT to DIN, both
  line tables walk the board station to station, and each string is fed from the XIAO pin the firmware expects.
- Gerber and drill files export cleanly from KiCad.
- The decoder and tracker logic were run on **real Sound Transit feed captures**: Saturday 10 Oct (34 Link vehicles, 8
  polls) and Monday 12 Oct (31 vehicles, 7 polls, fetched with the personal API key). On both days every train with
  measurable movement (33 of 33 and 30 of 30) had a trip-id direction hint that matched its actual movement.
- The sketch **compiles for the XIAO ESP32-S3** with the real ESP32 core (3.3.12) and Adafruit NeoPixel 1.12.3.

**Not verified - you are the first to run it**

- No board has been manufactured, assembled or powered. The firmware has never run on a real ESP32 (Wi-Fi, TLS download
  and LED timing are compiled but untested), and the LED power numbers are calculations, not measurements.
- LED orientation: the plain **SK6812MINI** pad pattern in KiCad's library is assumed; datasheets number the corners
  differently. The board marks pin 1 (DOUT) with a silkscreen dot - see the first-LED check in the build guide.
- The XIAO socket footprint was derived from Seeed's published footprint (pads 15.24 mm apart); test-fit your module on a
  1:1 printout before ordering.
- Direction hints rely on how Sound Transit numbers trips. Saturday and Monday agree; the movement check overrides the hint
  anyway if the scheme ever changes (`tools/capture_feed.py` records a new capture to re-check).

## Rebuilding / changing the map

Everything is regenerated from `hardware/link_layout.py` (stations, coordinates, LED spacing, layout): edit it, then run
`powershell -ExecutionPolicy Bypass -File build_all.ps1` (needs KiCad 9, Python 3, Visual Studio C++ tools). The script
regenerates the schematic, PCB, firmware tables and fab files and re-runs every check.

## Credits and licences

Footprints and symbols come from the official KiCad libraries (CC-BY-SA 4.0 with the KiCad library exception). The XIAO
socket's pad geometry follows Seeed Studio's published footprint. Train data: Sound Transit Open Transit Data via
OneBusAway Puget Sound, subject to the [Transit Data Terms of Use](https://www.soundtransit.org/help-contacts/business-information/open-transit-data-otd).
Line colours (1 Line `#3DAE2B`, 2 Line `#00A0DF`) are from Sound Transit's brand guidelines. This project is not affiliated
with Sound Transit. No licence has been chosen for the code and board files yet - add one before you publish.
