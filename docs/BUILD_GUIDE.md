# Build guide

From Gerber files to a lit board. Nothing here has been done on real hardware yet, so the bring-up steps are
deliberately cautious - follow them in order and stop at the first surprise.

## 1. Parts

`hardware/fab/bom.csv` is the authoritative list (grouped, with designators). Summary:

| Qty | Part | Notes |
|---:|---|---|
| 115 | **SK6812MINI** RGB LED, 3.5 x 3.5 mm (3535) | The *plain* SK6812MINI. **Not** the "-E" variant: it has a different pad pattern. Check the datasheet pad drawing against the footprint (pads 1.6 x 0.85 mm at +/-1.75 mm x +/-0.875 mm). |
| 118 | 100 nF 0603 X7R capacitor | One beside every LED (C1-C115) and one at each driver chip (C201-C203) |
| 1 | **Seeed XIAO ESP32-S3** + two 1x7 female headers (2.54 mm) | Or solder the module straight in. Must be the **S3** (needs 3 free RMT channels - the C3/C6 have only 2) |
| 3 | 74AHCT1G125, SOT-23-5 | 3.3 V to 5 V data drivers (SN74AHCT1G125DBVR) |
| 3 / 3 / 3 | 1 k / 10 k / 330 ohm 0603 | Driver input resistor / pulldown / output series resistor |
| 1 | AO3401A P-MOSFET, SOT-23 | Reverse-polarity protection |
| 1 | SS14 Schottky, SMA | Feeds the XIAO from the 5 V rail without back-feeding USB |
| 1 | 1812 resettable fuse, 3 A hold | |
| 1 | 1000 uF 10 V (or 16 V) electrolytic, 8 mm, 3.5 mm pitch | |
| 1 | DC barrel jack 5.5 x 2.1 mm (PJ-002A / DC-005 style), horizontal | **Centre positive** supply. Check with a meter that the pad marked `VIN` connects to the *centre pin* of your jack. |
| 1 | 6 x 6 mm tactile switch, through-hole | MODE button |
| 1 | 1x4 female header (optional) | I2C expansion (SDA D9, SCL D10, 3V3, GND) - not used by the firmware |
| - | **5 V DC supply, 3 A** (more is fine) | |

Power: 115 LEDs at full white could draw ~7 A, so the firmware limits the total to 1.8 A (`MAX_MILLIAMPS`) and the
board is fused at 3 A. A 5 V / 3 A supply is plenty. Typical use (a few dozen dimly lit LEDs) is a few hundred mA.

## 2. Ordering the board

Upload `hardware/fab/seattle-link-tracker_gerbers.zip`.

| Setting | Value |
|---|---|
| Layers / thickness / copper | 2 / 1.6 mm / 1 oz |
| Size | 154 x 344 mm (large - get a quote first; check the maker's size limit and any panel-size price steps) |
| Solder mask / silkscreen | **Black (or dark) / white** recommended - the white map and labels then read like a transit diagram |
| Surface finish | Lead-free HASL is fine; ENIG looks nicer |
| Min track / space, via | 0.2 mm / 0.2 mm, 0.6 mm pad with 0.3 mm drill |

**Optional SMD assembly** (JLCPCB-style): use `bom.csv` and `jlcpcb_cpl.csv`. The sheets contain **no supplier part
numbers** - pick matching parts at order time. Then, in the assembler's placement preview, check the rotation of every
SK6812MINI (marker dot = DOUT pad, see below), SOT-23-5 and SOT-23: libraries and assemblers disagree about rotation
for some parts, and they offer per-part corrections. The through-hole parts (XIAO sockets, jack, capacitor, button) are
yours to solder either way.

## 3. Assembling

**Orientation of the LEDs.** Every LED has a small silkscreen **dot** just beyond its DOUT pad (KiCad calls it pin 1).
The data flows from pad `DIN` to pad `DOUT`; `DIN` is diagonally opposite `DOUT`, and `VDD` sits next to `DIN`.
Look at your LED's datasheet pad drawing and make sure the pad you treat as DOUT is the one nearest the dot. If you are
unsure, assemble **one** LED, finish steps 4-5 and see whether it lights - a wrong orientation just doesn't work.

Suggested order:

1. **Controller section first**: Q1, F1, D1, the three 74AHCT1G125 with their resistors and capacitors, then CB1, J1, the
   XIAO sockets, SW1 (and J2 if you want it). Do not fit the XIAO yet.
2. **Test the supply**: with no LEDs fitted, apply 5 V from a bench supply with a 300 mA limit. It should draw almost
   nothing. Measure 5.0 V on the `+5V` net (e.g. across CB1) and **0 V if you reverse the supply leads** (Q1 working).
   Then plug in the XIAO (expect very roughly 0.1 A, an estimate) and check that its USB port still works.
3. **Fit three LEDs on each string** *with their capacitors*: LED1-LED3 (trunk, at the junction), LED41-LED43 (south,
   at the Federal Way end) and LED80-LED82 (east, next to the junction); see [LED_MAP.md](LED_MAP.md). Flash the firmware
   (below) and watch the boot test: those LEDs light in turn. Fix any problem now, while there are only a few LEDs.
4. Fit all remaining LEDs and capacitors. Re-run the test: a white dot should walk down every string with no gaps and
   no jumps, then each line paints itself green / blue from Lynnwood to its far terminus.

Hot-air / reflow or an iron with a fine tip both work: every LED pad is exposed on the sides. Do the capacitors first.

## 4. First power-up checklist

- [ ] Nothing hot, no smell; expect an idle current of very roughly 0.2-0.3 A with the firmware running and the map dimly lit (an estimate: ~1 mA per LED plus the ESP32).
- [ ] Serial monitor (115200 baud, **USB CDC On Boot: Enabled**) shows the boot test and `[mode] ...`.
- [ ] The boot walk lights **all** LEDs of **all three** strings. A string that is dead from LED *n* onward points at LED
  *n* (solder, orientation or a dead part); a string that is dead entirely points at its driver chip (U2-U4) or R7-R9.
- [ ] Demo mode (no Wi-Fi configured) shows moving dots on both lines.
- [ ] Live mode: serial prints `[feed] 34 link vehicles, ...` roughly every 20 s (numbers vary with the time of day;
  service is roughly 5 am to midnight, so at night there are no trains and that is correct).

## 5. Flashing the firmware

See [FIRMWARE.md](FIRMWARE.md). You power the LEDs from the barrel jack; USB-C on the XIAO only powers the processor
(the LED rail is isolated from USB on purpose), so the LEDs stay dark while only USB is connected.

## 6. Mounting

Six M3 holes: four near the corners and two on the edges. The board is flat and fragile at this size; mount it on a
rigid backer or in a frame. A sheet of light-diffusing acrylic ~5-10 mm above the LEDs softens the dots. Leave the barrel
jack and USB-C accessible on the right-hand edge (bottom right of the board when the map is upright).

## 7. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Board dead, 0 V on `+5V` | Supply polarity reversed (Q1 blocks it), jack pads not matching your jack, fuse F1 tripped |
| LEDs show wrong colours or flicker | LED orientation, missing cap, marginal 5 V; check the 330 ohm resistor (R7-R9) |
| A string lights only up to some LED | That LED (or the next) is not soldered / rotated |
| Two LEDs light identically at the start of a string | A solder bridge between neighbouring pads |
| Everything amber, breathing | No data for 3 min: check Wi-Fi/credentials, serial output, API key / HTTP 429 |
| Trains move the wrong way | Open an issue with a serial `s` dump; the tracker overrides the trip-id hint with measured movement within a minute or so |
| Wi-Fi never connects | 2.4 GHz network required; SSID / password in `secrets.h` |
