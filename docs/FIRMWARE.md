# Firmware guide

## Setup (Arduino IDE 2.x)

1. *File > Preferences > Additional boards manager URLs*: add
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
2. *Boards Manager*: install **esp32 by Espressif Systems** (tested with **3.3.12**).
3. *Library Manager*: install **Adafruit NeoPixel** (tested with **1.12.3**).
4. *Tools*: Board **XIAO_ESP32S3**, **USB CDC On Boot: Enabled** (otherwise the serial monitor stays empty), keep the
   other defaults.
5. Open `firmware/seattle_link_tracker/seattle_link_tracker.ino`, create `secrets.h` (see below), upload over the XIAO's USB-C port.
   If the port does not appear: hold the XIAO's **B** (boot) button while plugging in USB, then upload.

Only the XIAO **ESP32-S3** is supported: the sketch drives three LED strings and the ESP32-C3/C6 have only two RMT
transmit channels.

## secrets.h (private) and config.h (settings)

`secrets.h` holds what must not be shared or published: copy `secrets.example.h` to `secrets.h` and fill in
`WIFI_SSID`, `WIFI_PASSWORD` (2.4 GHz; **empty SSID = built-in demo**) and `OBA_API_KEY`. It is listed in `.gitignore`.
If `secrets.h` is missing, `config.h` falls back to an empty SSID and the shared `"TEST"` key.

| `config.h` setting | Meaning |
|---|---|
| `FEED_HOST`, `FEED_PATH` | The feed URL (key is appended from `OBA_API_KEY`) |
| `POLL_INTERVAL_MS` | Fetch period (default 20 s; the feed refreshes about every 10-30 s). Backs off automatically after errors |
| `BRIGHTNESS_LEVELS`, `DEFAULT_BRIGHTNESS_INDEX` | Master brightness steps the button cycles through (stored in flash) |
| `MAX_MILLIAMPS` | Power limiter: the whole picture is scaled down if its estimated current exceeds this (default 1800) |
| `MAP_GLOW_STATION`, `MAP_GLOW_TRACK` | How bright the idle map is (stations dim white; track LEDs faintly line-coloured). Set `MAP_GLOW_TRACK 0` for a fully dark map |
| `TAIL_STEPS`, `TAIL_GAIN` | Length (in LED steps) and brightness of the tail behind each train. Shorter = tidier at rush hour |
| `DISPLAY_SMOOTH_S` | Glide time constant |
| `STALE_SECONDS`, `TRAIN_TIMEOUT_MS`, `OFFLINE_AFTER_MS` | When to ignore old GPS fixes / forget a train / show the "no data" animation |
| `TRIP_DIGIT_*` | Which digit of the trip number means which direction (see below) |
| `ROOT_CA_PEM` | Optional: paste the "Amazon Root CA 1" PEM to verify the server certificate. By default the TLS certificate is **not** verified (the data is public and read-only, but anyone on your network could feed the board fake trains) |

## Data source and API key

The board reads one URL:

```
https://api.pugetsound.onebusaway.org/api/gtfs_realtime/vehicle-positions-for-agency/40.pb?key=<KEY>
```

It is Sound Transit's GTFS-realtime "vehicle positions" feed (agency 40: Link, Sounder, Tacoma Link and ST Express
buses; about 7 KB on a Saturday afternoon). Link vehicles are picked out by `route_id`: **`100479` = 1 Line, `2LINE` = 2 Line**. Each Link
vehicle gives an id, a trip id, a latitude/longitude and a GPS time; there is no bearing, next-stop or direction field,
which is why the direction logic below exists.

**Keys.** Sound Transit asks developers to request their own key by emailing **oba_api_key@soundtransit.org**
(first and last name, a contact email, and confirmation that you accept the
[Transit Data Terms of Use](https://www.soundtransit.org/help-contacts/business-information/open-transit-data-otd));
processing is stated as up to 20 business days. The shared
`TEST` key worked for this feed during development but other OneBusAway endpoints answered `429 rate limit exceeded`
for it, so do not rely on it for a board that stays on. A personal key was not rate limited on any call tried. Note that
the vehicle-positions `.pb` URL also returned 200 for a made-up key in one test (probably a CDN-cached response), so a
200 does not prove your key is valid; check `[net]` messages and the REST sample call in the key email if in doubt.

## Modes, button, serial

- **Live**: real trains. Before the first successful download, and again if no good feed arrives for 3 minutes, every
  station breathes **amber** ("no data").
- **Demo**: 10 simulated trains that run the real pipeline (also used automatically when `WIFI_SSID` is empty).
- Button (`MODE`): short press = next brightness; hold 1.5 s = switch live / demo.
- Serial 115200: `s` status and a table of tracked trains (with direction and why), `d` toggle demo, `t` wiring test.

## How a train is placed and drawn

1. Each vehicle's GPS fix is projected onto the straight-line path through its line's station coordinates, giving a
   position in *station units* (e.g. 10.35 = 35 % of the way from the 11th to the 12th station). Fixes more than
   1.2 km from the line (maintenance yards) are ignored; so are vehicles with no trip (layovers) and fixes older than
   150 s.
2. **Direction**: the last number of the trip id starts with a digit that encodes the direction. Observed on
   Saturday 10 Oct 2026: 1 Line `...1xxx` = toward Lynnwood, `...2xxx` = toward Federal Way; 2 Line `...3xxx` = toward
   Lynnwood, `...4xxx` = toward Redmond. That is only a *hint*: as soon as a train has moved ~40-100 m between two
   fixes, its measured movement decides. In the replayed real data the hint and the measured movement agreed for every
   train (33 of 33).
3. Between feed updates the position is extrapolated at the train's measured speed (capped at 60 s) and smoothed, so
   dots glide.
4. A train is drawn as a bright head on the nearest LED(s) with a tail of `TAIL_STEPS` LEDs behind it. A train standing
   in a station lights the station LED.

The same numbering was seen on a weekday (Monday 12 Oct 2026: 30 of 30 trains with measurable movement agreed with their
hint). If Sound Transit ever changes the scheme, nothing breaks (movement overrides the hint); update `TRIP_DIGIT_*` to
restore instant arrows. `tools/capture_feed.py` records feeds for re-checking, and
`firmware\test\run_tests.ps1 -PollsDir <folder>` replays them.

## Tests (on a PC)

```
powershell -ExecutionPolicy Bypass -File firmware\test\run_tests.ps1        # replays real feed captures through the tracker
powershell -ExecutionPolicy Bypass -File firmware\test\build_sketch_mock.ps1 # compiles the real sketch against mock Arduino headers and runs the demo
```

`run_tests.ps1` builds `test_tracker.cpp` with g++ if present, otherwise with the Visual Studio C++ tools, and checks the
protobuf decoder on a full 89-entity feed (and that a truncated feed is rejected), replays 8 real consecutive polls,
checks every train's head LED is lit, that station coordinates project to themselves, that both lines share exactly the
trunk LEDs and every LED belongs to exactly one place on the map, and runs the demo for 3 simulated minutes.

The authoritative ESP32 build is the Arduino IDE (or `arduino-cli compile --fqbn esp32:esp32:XIAO_ESP32S3 firmware/seattle_link_tracker`).

## Files

| File | Role |
|---|---|
| `seattle_link_tracker.ino` | Wi-Fi + HTTPS download task, LED output (gamma, brightness, power limit), button, serial, boot wiring test |
| `gtfs_rt.h` | Allocation-free streaming protobuf decoder for the few GTFS-realtime fields needed |
| `tracker.h` | Projection, direction logic, smoothing, drawing - no Arduino dependencies |
| `demo.h` | Simulated trains |
| `board_map.h` | **Generated** LED/station tables - do not edit |
| `config.h` | Settings (look, power limit, timing) |
| `secrets.h` | Your Wi-Fi and API key (git-ignored; template: `secrets.example.h`) |
