// ============================================================================================
// tracker.h - turns GPS fixes into a picture on the board.  No Arduino dependencies.
//
//  1. Each vehicle's latitude/longitude is projected onto its line (a polyline through the station
//     coordinates) giving a position `s` in station units: 4.35 = 35% of the way from station 4 to 5.
//  2. Direction of travel: the trip id carries a hint, and the vehicle's own movement between fixes
//     overrides it as soon as it has moved a few dozen metres.
//  3. Between feed updates the position is extrapolated at the train's measured speed and smoothed,
//     so trains glide instead of hopping every 20 seconds.
//  4. Each train is drawn on the LED chain as a bright head with a fading tail that trails BEHIND it.
// ============================================================================================
#pragma once
#include <math.h>
#include <stdint.h>
#include <string.h>

#include "board_map.h"
#include "config.h"
#include "gtfs_rt.h"

#define LINE_MAX_STATIONS 32

struct LineGeom {
  uint8_t id;                       // 1 or 2
  int n;                            // stations
  int steps;                        // LED steps along the whole line
  const float* lat;
  const float* lon;
  const uint8_t* stepLed;           // LED number for every step
  const char* const* name;
  uint8_t r, g, b;
  float x[LINE_MAX_STATIONS], y[LINE_MAX_STATIONS];   // projected station coordinates, metres
};

struct Train {
  bool used = false;
  char id[20] = {0};
  uint8_t line = 0;                 // 1 or 2
  uint32_t tripHash = 0;
  uint32_t vehTs = 0;               // timestamp of the last GPS fix we used
  float sObs = 0;                   // position at that fix (station units)
  uint32_t obsMs = 0;               // local millis() that fix corresponds to
  float vel = 0;                    // station units per second (signed, + = toward higher station index)
  int8_t dirTrip = 0, dirMove = 0;  // direction hints (+1 / -1 / 0 unknown)
  float disp = 0;                   // displayed position in LED steps
  bool dispInit = false;
  uint32_t lastSeenMs = 0;
};

class Tracker {
 public:
  static const int MAX_TRAINS = 40;
  Train trains[MAX_TRAINS];
  LineGeom lines[2];
  uint32_t lastFeedMs = 0;
  uint32_t lastRenderMs = 0;
  int lastAccepted = 0;             // vehicles accepted from the latest feed

  void begin() {
    setup(lines[0], 1, LINE1_STATIONS, LINE1_STEPS, LINE1_LAT, LINE1_LON, LINE1_STEP_LED, LINE1_NAME, LINE1_R, LINE1_G, LINE1_B);
    setup(lines[1], 2, LINE2_STATIONS, LINE2_STEPS, LINE2_LAT, LINE2_LON, LINE2_STEP_LED, LINE2_NAME, LINE2_R, LINE2_G, LINE2_B);
  }

  void reset() {
    for (int i = 0; i < MAX_TRAINS; i++) trains[i].used = false;
    lastFeedMs = 0;
    lastRenderMs = 0;
    lastAccepted = 0;
  }

  // ---- geometry ---------------------------------------------------------------------------
  static float kx() { static float v = 111320.0f * cosf(47.6f * 3.14159265f / 180.0f); return v; }
  static float ky() { return 110540.0f; }

  // Project a coordinate onto a line.  Returns false if it is further than MAX_OFF_LINE_M away.
  bool project(const LineGeom& L, float lat, float lon, float& s, float& distM) const {
    float px = (lon + 122.3f) * kx(), py = (lat - 47.6f) * ky();
    float best = 1e30f, bestS = 0;
    for (int i = 0; i + 1 < L.n; i++) {
      float ax = L.x[i], ay = L.y[i], bx = L.x[i + 1], by = L.y[i + 1];
      float dx = bx - ax, dy = by - ay;
      float len2 = dx * dx + dy * dy;
      float t = len2 > 0 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
      if (t < 0) t = 0;
      if (t > 1) t = 1;
      float qx = ax + t * dx - px, qy = ay + t * dy - py;
      float d2 = qx * qx + qy * qy;
      if (d2 < best) { best = d2; bestS = (float)i + t; }
    }
    distM = sqrtf(best);
    s = bestS;
    return distM <= MAX_OFF_LINE_M;
  }

  static int8_t tripHint(uint8_t line, const char* tail) {
    char c = tail[0];
    if (line == 1) {
      if (c == TRIP_DIGIT_LINE1_TO_LYNNWOOD) return -1;
      if (c == TRIP_DIGIT_LINE1_TO_FEDWAY) return +1;
    } else {
      if (c == TRIP_DIGIT_LINE2_TO_LYNNWOOD) return -1;
      if (c == TRIP_DIGIT_LINE2_TO_REDMOND) return +1;
    }
    return 0;
  }

  static uint8_t lineOf(const char* route) {
    if (strcmp(route, LINE1_ROUTE_ID) == 0) return 1;
    if (strcmp(route, LINE2_ROUTE_ID) == 0) return 2;
    return 0;
  }

  // ---- ingest a new snapshot of the feed ----------------------------------------------------
  // feedTs = the feed header's timestamp (POSIX s); nowMs = millis() when it arrived.
  void ingest(const VehicleObs* obs, int count, uint32_t feedTs, uint32_t nowMs) {
    int accepted = 0;
    for (int i = 0; i < count; i++) {
      const VehicleObs& o = obs[i];
      uint8_t line = lineOf(o.route);
      if (!line || !o.hasTrip || !o.vehicle[0]) continue;       // other agencies, or a vehicle with no trip (layover)
      uint32_t age = feedTs > o.timestamp ? feedTs - o.timestamp : 0;
      if (age > (uint32_t)STALE_SECONDS) continue;
      const LineGeom& L = lines[line - 1];
      float s, dist;
      if (!project(L, o.lat, o.lon, s, dist)) continue;

      Train* t = find(o.vehicle);
      bool fresh = false;
      if (!t) { t = alloc(); if (!t) continue; fresh = true; }
      if (fresh || t->line != line || t->tripHash != o.tripHash) {
        bool keepDisp = !fresh && t->dispInit;
        float disp = t->disp;
        *t = Train();
        t->used = true;
        strncpy(t->id, o.vehicle, sizeof t->id - 1);
        t->line = line;
        t->tripHash = o.tripHash;
        t->vehTs = o.timestamp;
        t->sObs = s;
        t->dirTrip = tripHint(line, o.tripTail);
        if (keepDisp) { t->disp = disp; t->dispInit = true; }
      } else if (o.timestamp != t->vehTs && o.timestamp > t->vehTs) {
        float dt = (float)(o.timestamp - t->vehTs);
        float ds = s - t->sObs;
        if (fabsf(ds) >= 0.02f) t->dirMove = ds > 0 ? 1 : -1;     // moved ~40-100 m: trust the movement
        float v = ds / dt;
        const float vmax = 0.08f;                                  // station units / s (~ 100+ km/h on a short hop)
        if (v > vmax) v = vmax;
        if (v < -vmax) v = -vmax;
        t->vel = 0.5f * t->vel + 0.5f * v;
        if (fabsf(ds) < 0.004f) t->vel *= 0.5f;                    // standing at a platform
        t->sObs = s;
        t->vehTs = o.timestamp;
      }
      t->obsMs = nowMs - age * 1000UL;
      t->lastSeenMs = nowMs;
      accepted++;
    }
    for (int i = 0; i < MAX_TRAINS; i++)
      if (trains[i].used && nowMs - trains[i].lastSeenMs > TRAIN_TIMEOUT_MS) trains[i].used = false;
    lastAccepted = accepted;
    lastFeedMs = nowMs;
  }

  int8_t direction(const Train& t) const { return t.dirMove ? t.dirMove : t.dirTrip; }

  int activeTrains() const {
    int n = 0;
    for (int i = 0; i < MAX_TRAINS; i++) n += trains[i].used;
    return n;
  }

  // ---- draw ---------------------------------------------------------------------------------
  // Fills frame[LED_COUNT][3] with the picture for time nowMs.
  void render(uint32_t nowMs, uint8_t frame[LED_COUNT][3]) {
    float dt = lastRenderMs ? (nowMs - lastRenderMs) / 1000.0f : 0.0f;
    if (dt > 1.0f) dt = 1.0f;
    lastRenderMs = nowMs;
    int acc[LED_COUNT][3];
    drawBase(acc);

    const float alpha = 1.0f - expf(-dt / DISPLAY_SMOOTH_S);
    for (int i = 0; i < MAX_TRAINS; i++) {
      Train& t = trains[i];
      if (!t.used) continue;
      const LineGeom& L = lines[t.line - 1];
      float since = (nowMs - t.obsMs) / 1000.0f;
      if (since > 60.0f) since = 60.0f;
      if (since < 0) since = 0;
      int8_t dir = direction(t);
      float v = t.vel;
      if (dir && v * dir < 0) v = 0;                               // measured speed contradicts the direction: don't run backwards
      float s = t.sObs + v * since;
      if (s < 0) s = 0;
      if (s > L.n - 1) s = (float)(L.n - 1);
      float target = s * STEPS_PER_SEGMENT;
      if (!t.dispInit) { t.disp = target; t.dispInit = true; }
      else t.disp += (target - t.disp) * alpha;
      drawTrain(L, t.disp, dir, acc);
    }
    for (int i = 0; i < LED_COUNT; i++)
      for (int c = 0; c < 3; c++) frame[i][c] = acc[i][c] > 255 ? 255 : (uint8_t)acc[i][c];
  }

  // Dim "no data" animation: every station breathes amber.
  void renderOffline(uint32_t nowMs, uint8_t frame[LED_COUNT][3]) {
    float ph = 0.5f + 0.5f * sinf(nowMs / 700.0f);
    for (int i = 0; i < LED_COUNT; i++) {
      float k = LED_IS_STATION[i] ? (0.15f + 0.85f * ph) : 0.0f;
      frame[i][0] = (uint8_t)(90 * k);
      frame[i][1] = (uint8_t)(35 * k);
      frame[i][2] = 0;
    }
  }

 private:
  static void setup(LineGeom& L, uint8_t id, int n, int steps, const float* lat, const float* lon,
                    const uint8_t* stepLed, const char* const* name, uint8_t r, uint8_t g, uint8_t b) {
    L.id = id; L.n = n; L.steps = steps; L.lat = lat; L.lon = lon; L.stepLed = stepLed; L.name = name;
    L.r = r; L.g = g; L.b = b;
    for (int i = 0; i < n && i < LINE_MAX_STATIONS; i++) {
      L.x[i] = (lon[i] + 122.3f) * kx();
      L.y[i] = (lat[i] - 47.6f) * ky();
    }
  }

  Train* find(const char* id) {
    for (int i = 0; i < MAX_TRAINS; i++)
      if (trains[i].used && strncmp(trains[i].id, id, sizeof trains[i].id - 1) == 0) return &trains[i];
    return nullptr;
  }
  Train* alloc() {
    for (int i = 0; i < MAX_TRAINS; i++) if (!trains[i].used) return &trains[i];
    return nullptr;
  }

  static void add(int acc[LED_COUNT][3], int led, float w, uint8_t r, uint8_t g, uint8_t b) {
    if (w <= 0.0f) return;
    acc[led][0] += (int)(r * w + 0.5f);
    acc[led][1] += (int)(g * w + 0.5f);
    acc[led][2] += (int)(b * w + 0.5f);
  }

  void drawBase(int acc[LED_COUNT][3]) {
    for (int i = 0; i < LED_COUNT; i++) {
      acc[i][0] = acc[i][1] = acc[i][2] = 0;
      if (LED_IS_STATION[i]) {
        acc[i][0] = MAP_GLOW_STATION;
        acc[i][1] = MAP_GLOW_STATION;
        acc[i][2] = MAP_GLOW_STATION + MAP_GLOW_STATION / 4;
      } else if (MAP_GLOW_TRACK) {
        uint8_t m = LED_LINE_MASK[i];
        if (m & 1) { acc[i][0] += LINE1_R * MAP_GLOW_TRACK / 255; acc[i][1] += LINE1_G * MAP_GLOW_TRACK / 255; acc[i][2] += LINE1_B * MAP_GLOW_TRACK / 255; }
        if (m & 2) { acc[i][0] += LINE2_R * MAP_GLOW_TRACK / 255; acc[i][1] += LINE2_G * MAP_GLOW_TRACK / 255; acc[i][2] += LINE2_B * MAP_GLOW_TRACK / 255; }
      }
    }
  }

  // A train at fractional step `pos`: head weight is a 1-LED-wide triangle (so it glides between LEDs),
  // the tail extends opposite to the direction of travel.
  void drawTrain(const LineGeom& L, float pos, int8_t dir, int acc[LED_COUNT][3]) const {
    int lo = (int)floorf(pos - TAIL_STEPS) - 1, hi = (int)ceilf(pos + TAIL_STEPS) + 1;
    for (int j = lo; j <= hi; j++) {
      if (j < 0 || j >= L.steps) continue;
      float d = (pos - (float)j) * (dir ? (float)dir : 1.0f);      // > 0: this LED is behind the head
      float w = 0.0f;
      float ad = fabsf(pos - (float)j);
      if (ad < 1.0f) w = 1.0f - ad;                                // head
      if (dir) {
        if (d > 0.0f && d < TAIL_STEPS) {
          float k = 1.0f - d / TAIL_STEPS;
          float tw = TAIL_GAIN * k * k;
          if (tw > w) w = tw;
        }
      } else if (ad < 1.8f) {                                      // unknown direction: soft symmetric glow
        float k = 1.0f - ad / 1.8f;
        float gw = 0.5f * k;
        if (gw > w) w = gw;
      }
      add(acc, L.stepLed[j], w, L.r, L.g, L.b);
    }
  }
};
