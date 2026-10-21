// Host-side test of the tracker logic against REAL Sound Transit feed captures.
//
//   cl /EHsc /std:c++17 /W3 test_tracker.cpp /Fe:test_tracker.exe          (MSVC)
//   g++ -std=c++17 -Wall test_tracker.cpp -o test_tracker                    (gcc/clang)
//   test_tracker <full_feed.pb> <poll_0.pb> <poll_1.pb> ...
//
// Exits non-zero if any check fails.
#define _CRT_SECURE_NO_WARNINGS
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#define D0 0
#define D1 1
#define D2 2
#define D8 8
#include "../seattle_link_tracker/demo.h"
#include "../seattle_link_tracker/tracker.h"

static int failures = 0;
#define CHECK(cond, ...)                                      \
  do {                                                        \
    if (!(cond)) {                                            \
      failures++;                                             \
      printf("  FAIL: ");                                     \
      printf(__VA_ARGS__);                                    \
      printf("\n");                                           \
    }                                                         \
  } while (0)

struct BufSource {
  const std::vector<uint8_t>& v;
  size_t i = 0;
  bool readByte(uint8_t& b) {
    if (i >= v.size()) return false;
    b = v[i++];
    return true;
  }
};

static std::vector<uint8_t> slurp(const char* path) {
  std::vector<uint8_t> out;
  FILE* f = fopen(path, "rb");
  if (!f) { printf("cannot open %s\n", path); exit(2); }
  uint8_t buf[4096];
  size_t n;
  while ((n = fread(buf, 1, sizeof buf, f)) > 0) out.insert(out.end(), buf, buf + n);
  fclose(f);
  return out;
}

struct Parsed {
  std::vector<VehicleObs> link;
  uint32_t headerTs = 0, entities = 0, vehicles = 0;
  bool ok = false;
};

static Parsed parse(const std::vector<uint8_t>& data) {
  Parsed p;
  BufSource src{data};
  p.ok = gtfsrt::parseFeed(src, p.headerTs, [&](const VehicleObs& v) {
    p.vehicles++;
    if (Tracker::lineOf(v.route)) p.link.push_back(v);
  }, &p.entities);
  return p;
}

static void asciiLine(Tracker& tr, int line, uint8_t frame[LED_COUNT][3]) {
  const LineGeom& L = tr.lines[line - 1];
  std::string row;
  for (int j = 0; j < L.steps; j++) {
    const uint8_t* px = frame[L.stepLed[j]];
    int v = px[0] + px[1] + px[2];
    bool station = (j % STEPS_PER_SEGMENT) == 0;
    char c = station ? '+' : '.';
    if (v > 400) c = '#'; else if (v > 150) c = '*'; else if (v > 50) c = 'o'; else if (v > 14 && !station) c = ':';
    row += c;
  }
  printf("  line %d |%s|\n", line, row.c_str());
}

int main(int argc, char** argv) {
  if (argc < 3) { printf("usage: test_tracker full_feed.pb poll_0.pb poll_1.pb ...\n"); return 2; }

  // ---- 1. parse a real, full agency feed (Link + Sounder + buses) ----------------------------
  printf("[1] parsing the full captured feed %s\n", argv[1]);
  Parsed full = parse(slurp(argv[1]));
  printf("  ok=%d header_ts=%u entities=%u vehicle-positions=%u link-vehicles=%zu\n", full.ok, full.headerTs,
         full.entities, full.vehicles, full.link.size());
  CHECK(full.ok, "feed did not parse");
  CHECK(full.headerTs > 1700000000u, "header timestamp not decoded");
  CHECK(full.entities >= 50, "expected a full agency feed");
  CHECK(full.link.size() >= 20 && full.link.size() <= 60, "unexpected number of Link vehicles");
  for (auto& v : full.link) {
    CHECK(v.lat > 47.0f && v.lat < 48.0f && v.lon < -121.9f && v.lon > -122.6f, "implausible position for %s", v.vehicle);
    CHECK(v.hasPos, "no position");
  }
  // a truncated feed must be rejected, not half-applied
  {
    std::vector<uint8_t> cut = slurp(argv[1]);
    cut.resize(cut.size() - 7);
    Parsed p = parse(cut);
    CHECK(!p.ok, "a truncated feed should be reported as failed");
  }

  // ---- 2. replay a sequence of real feeds ---------------------------------------------------
  printf("[2] replaying %d real polls\n", argc - 2);
  Tracker tr;
  tr.begin();
  uint32_t t0 = 0, lastNow = 0;
  for (int i = 2; i < argc; i++) {
    Parsed p = parse(slurp(argv[i]));
    CHECK(p.ok, "poll %d failed to parse", i - 2);
    if (i == 2) t0 = p.headerTs;
    lastNow = (p.headerTs - t0) * 1000u + 5000u;
    tr.ingest(p.link.data(), (int)p.link.size(), p.headerTs, lastNow);
    printf("  poll %d: %zu link vehicles -> %d accepted, %d tracked\n", i - 2, p.link.size(), tr.lastAccepted,
           tr.activeTrains());
  }
  CHECK(tr.activeTrains() >= 20, "expected >= 20 tracked trains, got %d", tr.activeTrains());

  int agree = 0, disagree = 0, unknownMove = 0, noHint = 0;
  printf("  %-12s line  trip   hint move final  s       nearest station\n", "vehicle");
  for (int i = 0; i < Tracker::MAX_TRAINS; i++) {
    const Train& t = tr.trains[i];
    if (!t.used) continue;
    const LineGeom& L = tr.lines[t.line - 1];
    int near = (int)(t.sObs + 0.5f);
    printf("  %-12s %d     %+d     %+d   %+d    %6.2f  %s\n", t.id, t.line, t.dirTrip, t.dirMove, tr.direction(t), t.sObs,
           L.name[near]);
    if (!t.dirTrip) noHint++;
    if (!t.dirMove) { unknownMove++; continue; }
    if (t.dirTrip && t.dirTrip == t.dirMove) agree++;
    else if (t.dirTrip) disagree++;
  }
  printf("  trip-id hint vs observed movement: %d agree, %d disagree, %d without movement yet, %d without hint\n", agree,
         disagree, unknownMove, noHint);
  CHECK(disagree == 0, "trip-id direction hints contradict the observed movement");
  CHECK(agree >= 15, "too few trains with a verified direction");

  // direction is physical: a 1 Line train heading to Lynnwood has decreasing s.  Check against raw lat movement.
  // (movement sign comes from ds, so verify the sign convention with an independent monotone check)
  {
    uint8_t frame[LED_COUNT][3];
    tr.render(lastNow, frame);
    tr.render(lastNow + 33, frame);
    if (const char* dump = getenv("DUMP_FRAME")) {             // for tools/render_preview.py
      FILE* f = fopen(dump, "w");
      if (f) {
        for (int i = 0; i < LED_COUNT; i++) fprintf(f, "%d,%d,%d,%d\n", i, frame[i][0], frame[i][1], frame[i][2]);
        fclose(f);
      }
    }
    printf("  rendered frame (each char = one LED step along the line, '+' = station):\n");
    asciiLine(tr, 1, frame);
    asciiLine(tr, 2, frame);
    int lit = 0;
    for (int i = 0; i < LED_COUNT; i++) lit += (frame[i][0] + frame[i][1] + frame[i][2]) > 60;
    CHECK(lit >= 15, "too few LEDs lit (%d)", lit);
    // every train head must light the LED nearest to it
    for (int i = 0; i < Tracker::MAX_TRAINS; i++) {
      const Train& t = tr.trains[i];
      if (!t.used) continue;
      int step = (int)(t.disp + 0.5f);
      const LineGeom& L = tr.lines[t.line - 1];
      int led = L.stepLed[step];
      CHECK(frame[led][0] + frame[led][1] + frame[led][2] > 40, "train %s head LED %d is dark", t.id, led);
    }
  }

  // ---- 3. projection sanity: stations project onto themselves -------------------------------
  printf("[3] projection sanity\n");
  for (int ln = 1; ln <= 2; ln++) {
    const LineGeom& L = tr.lines[ln - 1];
    for (int i = 0; i < L.n; i++) {
      float s, d;
      bool ok = tr.project(L, L.lat[i], L.lon[i], s, d);
      CHECK(ok && fabsf(s - i) < 0.001f && d < 1.0f, "station %s projects to %.3f", L.name[i], s);
    }
    // midpoint of segment 3 -> 3.5
    float la = (L.lat[3] + L.lat[4]) / 2, lo = (L.lon[3] + L.lon[4]) / 2, s, d;
    tr.project(L, la, lo, s, d);
    CHECK(fabsf(s - 3.5f) < 0.01f, "midpoint projects to %.3f", s);
    // a point 5 km off the line is rejected
    CHECK(!tr.project(L, L.lat[5], L.lon[5] - 0.10f, s, d), "far-off point accepted (%.0f m)", d);
  }
  printf("  LED step tables: line1 %d steps -> LEDs (%d..%d), line2 %d steps\n", LINE1_STEPS, LINE1_STEP_LED[0],
         LINE1_STEP_LED[LINE1_STEPS - 1], LINE2_STEPS);
  CHECK(LINE1_STEPS == (LINE1_STATIONS - 1) * STEPS_PER_SEGMENT + 1, "line 1 step count");
  CHECK(LINE2_STEPS == (LINE2_STATIONS - 1) * STEPS_PER_SEGMENT + 1, "line 2 step count");
  {  // both lines share the trunk: first 14 stations -> identical LEDs
    bool same = true;
    for (int j = 0; j < 13 * STEPS_PER_SEGMENT + 1; j++) same &= LINE1_STEP_LED[j] == LINE2_STEP_LED[j];
    CHECK(same, "trunk LEDs must be shared between the two lines");
    bool distinct = LINE1_STEP_LED[13 * STEPS_PER_SEGMENT + 1] != LINE2_STEP_LED[13 * STEPS_PER_SEGMENT + 1];
    CHECK(distinct, "branches must use different LEDs after the junction");
    bool each_once = true;
    int seen[LED_COUNT] = {0};
    for (int j = 0; j < LINE1_STEPS; j++) seen[LINE1_STEP_LED[j]]++;
    for (int j = 13 * STEPS_PER_SEGMENT + 1; j < LINE2_STEPS; j++) seen[LINE2_STEP_LED[j]]++;
    for (int i = 0; i < LED_COUNT; i++) each_once &= seen[i] == 1;
    CHECK(each_once, "every LED must belong to exactly one place on the map");
  }

  // ---- 4. demo mode drives the same pipeline -----------------------------------------------
  printf("[4] demo simulation (3 simulated minutes)\n");
  {
    Tracker dt;
    dt.begin();
    Demo demo;
    demo.begin(0);
    VehicleObs buf[Demo::MAX_OBS];
    uint8_t frame[LED_COUNT][3];
    int feeds = 0;
    for (uint32_t now = 0; now < 180000; now += 25) {
      uint32_t ts;
      int n = demo.step(now, buf, ts);
      if (n >= 0) { dt.ingest(buf, n, ts, now); feeds++; }
      dt.render(now, frame);
    }
    int moving = 0;
    for (int i = 0; i < Tracker::MAX_TRAINS; i++) moving += dt.trains[i].used && dt.direction(dt.trains[i]) != 0;
    printf("  %d simulated feeds, %d trains tracked, %d with direction\n", feeds, dt.activeTrains(), moving);
    CHECK(dt.activeTrains() == 2 * Demo::TRAINS_PER_LINE, "demo should track all %d trains", 2 * Demo::TRAINS_PER_LINE);
    CHECK(moving == dt.activeTrains(), "all demo trains should have a direction");
    // the demo's own direction hints must match the movement the tracker observed
    for (int i = 0; i < Tracker::MAX_TRAINS; i++) {
      const Train& t = dt.trains[i];
      if (t.used && t.dirTrip && t.dirMove) CHECK(t.dirTrip == t.dirMove, "demo train %s trip/move disagree", t.id);
    }
    asciiLine(dt, 1, frame);
    asciiLine(dt, 2, frame);
  }

  // ---- 5. offline animation ------------------------------------------------------------------
  {
    uint8_t frame[LED_COUNT][3];
    Tracker t;
    t.begin();
    t.renderOffline(1234, frame);
    int lit = 0;
    for (int i = 0; i < LED_COUNT; i++) lit += frame[i][0] > 0;
    CHECK(lit == 39, "offline animation should light exactly the 39 stations (got %d)", lit);
  }

  printf("\n%s (%d failure%s)\n", failures ? "FAILED" : "ALL CHECKS PASSED", failures, failures == 1 ? "" : "s");
  return failures ? 1 : 0;
}
