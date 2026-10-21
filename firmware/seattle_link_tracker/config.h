// ============================================================================================
// config.h - the settings you are expected to edit.
// ============================================================================================
#pragma once

// ---- Secrets: Wi-Fi and API key --------------------------------------------------------------
// Your Wi-Fi name/password and your OneBusAway API key live in secrets.h (next to this file), which is kept out of
// version control.  Copy secrets.example.h to secrets.h and fill it in.  Without it the board runs the built-in DEMO.
#if defined(__has_include)
#if __has_include("secrets.h")
#include "secrets.h"
#endif
#endif
#ifndef WIFI_SSID
#define WIFI_SSID      ""         // 2.4 GHz network.  Empty = built-in DEMO (simulated trains)
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD  ""
#endif

// ---- Live data -----------------------------------------------------------------------------
// Sound Transit publishes Link vehicle positions as a GTFS-realtime feed through OneBusAway Puget Sound.
// "TEST" is the shared public demo key: fine for trying the board, but it is rate limited.  For a board you
// leave running, use your own free key (email oba_api_key@soundtransit.org; see docs/FIRMWARE.md).
#ifndef OBA_API_KEY
#define OBA_API_KEY    "TEST"
#endif
#define FEED_HOST      "api.pugetsound.onebusaway.org"
#define FEED_PATH      "/api/gtfs_realtime/vehicle-positions-for-agency/40.pb?key=" OBA_API_KEY
#define POLL_INTERVAL_MS   20000UL   // how often to fetch (the feed itself only updates every ~10-30 s)

// TLS: by default the server certificate is NOT verified (the data is public and read-only).
// To verify it, paste the PEM of "Amazon Root CA 1" into ROOT_CA_PEM below.
// #define ROOT_CA_PEM "-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----\n"

// ---- Look & feel ---------------------------------------------------------------------------
#define BRIGHTNESS_LEVELS  { 40, 100, 200 }   // 0-255 master brightness steps (button cycles through them)
#define DEFAULT_BRIGHTNESS_INDEX 1
#define MAX_MILLIAMPS      1800               // the power limiter keeps total LED current below this
#define MAP_GLOW_STATION   10                 // 0-255 dim white glow of idle station LEDs
#define MAP_GLOW_TRACK     2                  // 0-255 faint line-coloured glow of idle track LEDs (0 = off)
#define TAIL_STEPS         2.2f               // length of the fading tail behind a moving train (LED steps)
#define TAIL_GAIN          0.50f              // brightness of the tail relative to the head
#define DISPLAY_SMOOTH_S   1.5f               // glide time-constant: larger = smoother, laggier

// ---- Hardware ------------------------------------------------------------------------------
#define BUTTON_PIN         D8                 // MODE button on the board (XIAO pin D8, to GND)
// Which XIAO pin drives which LED string is set by the board: see STRINGn_PIN in board_map.h.

// ---- Tracking behaviour --------------------------------------------------------------------
#define STALE_SECONDS      150     // ignore GPS fixes older than this
#define TRAIN_TIMEOUT_MS   120000UL// forget a train that has vanished from the feed for this long
#define OFFLINE_AFTER_MS   180000UL// show the "no data" animation if no good feed for this long
#define MAX_OFF_LINE_M     1200.0f // ignore vehicles further than this from the line (yards, shop tracks)

// Direction hint from the trip id.  Sound Transit trip ids end in "_<number>"; on Saturday 2026-10-10 the first
// digit encodes the direction.  The tracker double-checks every hint against the train's observed movement and
// the movement always wins, so a changed numbering scheme only costs a few seconds of arrow accuracy.
#define TRIP_DIGIT_LINE1_TO_LYNNWOOD  '1'
#define TRIP_DIGIT_LINE1_TO_FEDWAY    '2'
#define TRIP_DIGIT_LINE2_TO_LYNNWOOD  '3'
#define TRIP_DIGIT_LINE2_TO_REDMOND   '4'

#define DEMO_SPEEDUP       12.0f   // demo trains move this many times faster than real ones

#define SERIAL_BAUD        115200
