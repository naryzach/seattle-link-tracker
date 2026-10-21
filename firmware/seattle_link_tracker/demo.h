// ============================================================================================
// demo.h - simulated trains, for testing the board without Wi-Fi or an API key.
//
// The simulator produces the same kind of data the live feed does (vehicle id, route, trip id and a
// latitude/longitude interpolated between station coordinates), so it exercises the whole tracker
// pipeline: projection, direction detection, smoothing and drawing.
// ============================================================================================
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "board_map.h"
#include "config.h"
#include "gtfs_rt.h"

class Demo {
 public:
  static const int TRAINS_PER_LINE = 5;
  static const int MAX_OBS = 2 * TRAINS_PER_LINE;
  static const uint32_t FEED_MS = 4000;      // simulated feed period

  void begin(uint32_t nowMs) {
    for (int l = 0; l < 2; l++)
      for (int k = 0; k < TRAINS_PER_LINE; k++) {
        Sim& s = sim[l * TRAINS_PER_LINE + k];
        int n = l == 0 ? LINE1_STATIONS : LINE2_STATIONS;
        s.line = l + 1;
        s.n = n;
        s.s = (n - 1) * (k + 0.5f) / TRAINS_PER_LINE;
        s.dir = (k & 1) ? -1 : +1;
        s.speed = 0.0085f + 0.0008f * k;               // station units per second (x DEMO_SPEEDUP)
        s.trip = 1000 + l * 100 + k;
      }
    last = nowMs;
    nextFeed = nowMs;
  }

  // Advances the simulation.  When a simulated feed is due, fills `out` and returns the number of vehicles.
  int step(uint32_t nowMs, VehicleObs* out, uint32_t& feedTs) {
    float dt = (nowMs - last) / 1000.0f * DEMO_SPEEDUP;
    last = nowMs;
    for (int i = 0; i < 2 * TRAINS_PER_LINE; i++) {
      Sim& s = sim[i];
      s.s += s.dir * s.speed * dt;
      if (s.s >= s.n - 1) { s.s = (float)(s.n - 1); s.dir = -1; s.trip++; }
      if (s.s <= 0)       { s.s = 0;               s.dir = +1; s.trip++; }
    }
    if ((int32_t)(nowMs - nextFeed) < 0) return -1;
    nextFeed = nowMs + FEED_MS;
    feedTs = 1790000000UL + nowMs / 1000;
    int n = 0;
    for (int i = 0; i < 2 * TRAINS_PER_LINE; i++) {
      const Sim& s = sim[i];
      VehicleObs& o = out[n++];
      memset(&o, 0, sizeof o);
      snprintf(o.vehicle, sizeof o.vehicle, "demo-%d-%d", s.line, i);
      strcpy(o.route, s.line == 1 ? LINE1_ROUTE_ID : LINE2_ROUTE_ID);
      char digit = s.line == 1 ? (s.dir > 0 ? TRIP_DIGIT_LINE1_TO_FEDWAY : TRIP_DIGIT_LINE1_TO_LYNNWOOD)
                               : (s.dir > 0 ? TRIP_DIGIT_LINE2_TO_REDMOND : TRIP_DIGIT_LINE2_TO_LYNNWOOD);
      snprintf(o.tripTail, sizeof o.tripTail, "%c%03d", digit, s.trip % 1000);
      o.tripHash = 7919u * (uint32_t)(s.trip + 31 * i);
      o.hasTrip = o.hasPos = true;
      o.timestamp = feedTs - 2;
      locate(s, o.lat, o.lon);
    }
    return n;
  }

 private:
  struct Sim { uint8_t line; int n; float s; int8_t dir; float speed; int trip; };
  Sim sim[2 * TRAINS_PER_LINE];
  uint32_t last = 0, nextFeed = 0;

  static void locate(const Sim& s, float& lat, float& lon) {
    const float* LA = s.line == 1 ? LINE1_LAT : LINE2_LAT;
    const float* LO = s.line == 1 ? LINE1_LON : LINE2_LON;
    int i = (int)s.s;
    if (i >= s.n - 1) i = s.n - 2;
    float t = s.s - i;
    lat = LA[i] + (LA[i + 1] - LA[i]) * t;
    lon = LO[i] + (LO[i + 1] - LO[i]) * t;
  }
};
