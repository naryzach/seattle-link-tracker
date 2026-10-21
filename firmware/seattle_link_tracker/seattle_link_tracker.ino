// ============================================================================================
// Seattle Link Live Tracker  -  firmware for the Seattle Link tracker board (XIAO ESP32-S3)
//
//   * Fetches Sound Transit's GTFS-realtime vehicle positions over Wi-Fi every ~20 s
//   * Works out where every 1 Line / 2 Line train is and which way it is heading   (tracker.h)
//   * Draws them on the board's 115 RGB LEDs: green = 1 Line, blue = 2 Line, the bright head is the
//     train, the fading tail trails behind it so you can see where it is going
//
// Button: short press = brightness, long press = live <-> demo.  Serial (115200): 's' status, 'd' demo, 't' wiring test.
//
// Arduino IDE setup: see README.md ("Flashing the firmware").
// Needs: board package "esp32 by Espressif" (select "XIAO_ESP32S3"), library "Adafruit NeoPixel".
// ============================================================================================
#include <Adafruit_NeoPixel.h>
#include <Arduino.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>

#include "board_map.h"
#include "config.h"
#include "demo.h"
#include "gtfs_rt.h"
#include "tracker.h"

// ---- LED strings (three independent data lines, see board_map.h) -------------------------------
Adafruit_NeoPixel* strips[STRING_COUNT];       // created in setup() (the class owns a heap buffer: never copy it)

Tracker tracker;
Demo demo;
Preferences prefs;
uint8_t frame[LED_COUNT][3];
uint8_t gammaLut[256];

static const uint8_t brightnessSteps[] = BRIGHTNESS_LEVELS;
static const int brightnessCount = sizeof(brightnessSteps) / sizeof(brightnessSteps[0]);
int brightnessIndex = DEFAULT_BRIGHTNESS_INDEX;
bool demoMode = false;

// ---- shared state between the network task and the render loop ---------------------------------
static const int MAX_OBS = 64;
struct Snapshot {
  VehicleObs obs[MAX_OBS];
  int n = 0;
  uint32_t feedTs = 0;
  uint32_t arrivalMs = 0;
  uint32_t seq = 0;
};
Snapshot snap;
SemaphoreHandle_t snapMutex;
volatile int lastHttpCode = 0;
volatile uint32_t okFetches = 0, failedFetches = 0, lastFeedEntities = 0;

// ---------------------------------------------------------------------------------------------
// Network task
// ---------------------------------------------------------------------------------------------
struct HttpSource {
  WiFiClient* c;
  uint32_t timeoutMs;
  size_t count;
  bool readByte(uint8_t& b) {
    uint32_t t0 = millis();
    while (!c->available()) {
      if (!c->connected()) return false;           // server finished and closed
      if (millis() - t0 > timeoutMs) return false;
      delay(1);
    }
    int v = c->read();
    if (v < 0) return false;
    b = (uint8_t)v;
    count++;
    return true;
  }
};

static VehicleObs fetchBuf[MAX_OBS];

static bool fetchOnce() {
  WiFiClientSecure client;
#ifdef ROOT_CA_PEM
  client.setCACert(ROOT_CA_PEM);
#else
  client.setInsecure();
#endif
  client.setTimeout(8);
  HTTPClient http;
  http.setConnectTimeout(8000);
  http.setTimeout(8000);
  http.useHTTP10(true);                            // no chunked transfer-encoding: the body is the raw protobuf
  if (!http.begin(client, FEED_HOST, 443, FEED_PATH, true)) return false;
  http.addHeader("Accept", "application/x-protobuf");
  int code = http.GET();
  lastHttpCode = code;
  if (code != 200) {
    http.end();
    return false;
  }
  int expected = http.getSize();
  HttpSource src{http.getStreamPtr(), 6000, 0};
  uint32_t hdrTs = 0, entities = 0;
  int n = 0;
  bool ok = gtfsrt::parseFeed(
      src, hdrTs,
      [&](const VehicleObs& v) {
        if (Tracker::lineOf(v.route) && n < MAX_OBS) fetchBuf[n++] = v;
      },
      &entities);
  http.end();
  if (expected > 0 && src.count != (size_t)expected) ok = false;   // truncated download
  if (!ok || hdrTs == 0) return false;

  xSemaphoreTake(snapMutex, portMAX_DELAY);
  memcpy(snap.obs, fetchBuf, sizeof(VehicleObs) * n);
  snap.n = n;
  snap.feedTs = hdrTs;
  snap.arrivalMs = millis();
  snap.seq++;
  xSemaphoreGive(snapMutex);
  lastFeedEntities = entities;
  return true;
}

static void networkTask(void*) {
  uint32_t backoff = POLL_INTERVAL_MS;
  uint32_t wifiStart = 0;
  for (;;) {
    if (WiFi.status() != WL_CONNECTED) {
      if (wifiStart == 0 || millis() - wifiStart > 20000) {
        Serial.printf("[net] connecting to Wi-Fi \"%s\" ...\n", WIFI_SSID);
        WiFi.disconnect();
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        wifiStart = millis();
      }
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }
    if (wifiStart) {
      Serial.printf("[net] Wi-Fi up, IP %s\n", WiFi.localIP().toString().c_str());
      wifiStart = 0;
    }
    bool ok = fetchOnce();
    if (ok) {
      okFetches = okFetches + 1;
      backoff = POLL_INTERVAL_MS;
    } else {
      failedFetches = failedFetches + 1;
      backoff = backoff < 120000UL ? backoff + POLL_INTERVAL_MS : 120000UL;   // be polite after errors / HTTP 429
      Serial.printf("[net] fetch failed (HTTP %d), retry in %lu s\n", (int)lastHttpCode, (unsigned long)(backoff / 1000));
    }
    vTaskDelay(pdMS_TO_TICKS(backoff));
  }
}

// ---------------------------------------------------------------------------------------------
// LED output
// ---------------------------------------------------------------------------------------------
static void buildGamma() {
  for (int i = 0; i < 256; i++) {
    float v = powf(i / 255.0f, 2.0f) * 255.0f;
    int o = (int)(v + 0.5f);
    gammaLut[i] = (i > 0 && o == 0) ? 1 : (uint8_t)o;        // never let a lit LED round down to off
  }
}

static void show(const uint8_t f[LED_COUNT][3]) {
  const uint32_t master = brightnessSteps[brightnessIndex];
  uint8_t out[LED_COUNT][3];
  uint32_t sum = 0;
  for (int i = 0; i < LED_COUNT; i++)
    for (int c = 0; c < 3; c++) {
      uint32_t v = ((uint32_t)gammaLut[f[i][c]] * master + 127) / 255;
      if (f[i][c] && v == 0) v = 1;
      out[i][c] = (uint8_t)v;
      sum += v;
    }
  // power limiter: ~20 mA per colour channel at full scale plus ~1 mA idle per LED
  float mA = sum * 20.0f / 255.0f + LED_COUNT;
  if (mA > MAX_MILLIAMPS) {
    float k = (MAX_MILLIAMPS - LED_COUNT) / (mA - LED_COUNT);
    for (int i = 0; i < LED_COUNT; i++)
      for (int c = 0; c < 3; c++) out[i][c] = (uint8_t)(out[i][c] * k);
  }
  for (int s = 0; s < STRING_COUNT; s++) {
    for (int j = 0; j < STRING_LEN[s]; j++) {
      int idx = STRING_OFFSET[s] + j;
      strips[s]->setPixelColor(j, out[idx][0], out[idx][1], out[idx][2]);
    }
    strips[s]->show();
  }
}

static void clearAll() {
  memset(frame, 0, sizeof frame);
  show(frame);
}

// Boot-time wiring check: walks along every string, then paints each line end-to-end.
static void wiringTest() {
  Serial.println("[test] walking each LED string (all three strings in parallel)");
  int longest = 0;
  for (int s = 0; s < STRING_COUNT; s++) if (STRING_LEN[s] > longest) longest = STRING_LEN[s];
  for (int j = 0; j < longest; j++) {
    memset(frame, 0, sizeof frame);
    for (int s = 0; s < STRING_COUNT; s++) {
      if (j >= STRING_LEN[s]) continue;
      int idx = STRING_OFFSET[s] + j;
      frame[idx][0] = frame[idx][1] = frame[idx][2] = 120;
      if (LED_STATION_NAME[idx]) Serial.printf("  string %d led %2d -> %s\n", s, j, LED_STATION_NAME[idx]);
    }
    show(frame);
    delay(25);
  }
  for (int line = 1; line <= 2; line++) {
    const uint8_t* steps = line == 1 ? LINE1_STEP_LED : LINE2_STEP_LED;
    int n = line == 1 ? LINE1_STEPS : LINE2_STEPS;
    uint8_t r = line == 1 ? LINE1_R : LINE2_R, g = line == 1 ? LINE1_G : LINE2_G, b = line == 1 ? LINE1_B : LINE2_B;
    memset(frame, 0, sizeof frame);
    for (int i = 0; i < n; i++) {
      frame[steps[i]][0] = r; frame[steps[i]][1] = g; frame[steps[i]][2] = b;
      show(frame);
      delay(14);
    }
    delay(300);
  }
  clearAll();
}

// ---------------------------------------------------------------------------------------------
// Button
// ---------------------------------------------------------------------------------------------
static void startMode(bool useDemo) {
  demoMode = useDemo;
  tracker.reset();                                  // forget all trains
  if (useDemo) demo.begin(millis());
  Serial.printf("[mode] %s\n", useDemo ? "DEMO (simulated trains)" : "LIVE");
}

static void handleButton(uint32_t now) {
  static bool down = false;
  static uint32_t downAt = 0;
  static bool longDone = false;
  bool pressed = digitalRead(BUTTON_PIN) == LOW;
  if (pressed && !down) { down = true; downAt = now; longDone = false; }
  if (pressed && down && !longDone && now - downAt > 1500) {
    longDone = true;
    startMode(!demoMode);
  }
  if (!pressed && down) {
    down = false;
    if (!longDone && now - downAt > 40) {
      brightnessIndex = (brightnessIndex + 1) % brightnessCount;
      prefs.putUChar("bri", (uint8_t)brightnessIndex);
      Serial.printf("[ui] brightness %d/%d\n", brightnessIndex + 1, brightnessCount);
    }
  }
}

static void printStatus() {
  Serial.printf("[status] mode=%s wifi=%s ok=%lu fail=%lu http=%d entities=%lu trains=%d accepted=%d\n",
                demoMode ? "demo" : "live", WiFi.status() == WL_CONNECTED ? "up" : "down", (unsigned long)okFetches,
                (unsigned long)failedFetches, (int)lastHttpCode, (unsigned long)lastFeedEntities,
                tracker.activeTrains(), tracker.lastAccepted);
  for (int i = 0; i < Tracker::MAX_TRAINS; i++) {
    const Train& t = tracker.trains[i];
    if (!t.used) continue;
    const LineGeom& L = tracker.lines[t.line - 1];
    int near = (int)(t.sObs + 0.5f);
    int8_t d = tracker.direction(t);
    Serial.printf("  %-14s line %d  %-24s s=%5.2f dir=%+d (trip %+d, moved %+d) speed=%.4f st/s\n", t.id, t.line,
                  L.name[near < L.n ? near : L.n - 1], t.sObs, d, t.dirTrip, t.dirMove, t.vel);
  }
}

// ---------------------------------------------------------------------------------------------
void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(300);
  Serial.println("\nSeattle Link Live Tracker");
  buildGamma();
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  const int stringPins[STRING_COUNT] = {STRING0_PIN, STRING1_PIN, STRING2_PIN};
  for (int s = 0; s < STRING_COUNT; s++) {
    strips[s] = new Adafruit_NeoPixel(STRING_LEN[s], stringPins[s], NEO_GRB + NEO_KHZ800);
    strips[s]->begin();
    strips[s]->clear();
    strips[s]->show();
  }
  tracker.begin();
  prefs.begin("linkboard", false);
  brightnessIndex = prefs.getUChar("bri", DEFAULT_BRIGHTNESS_INDEX) % brightnessCount;
  snapMutex = xSemaphoreCreateMutex();

  wiringTest();

  bool haveWifi = strlen(WIFI_SSID) > 0;
  if (haveWifi) {
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    xTaskCreate(networkTask, "net", 16384, nullptr, 1, nullptr);
  } else {
    Serial.println("[mode] WIFI_SSID is empty (set it in secrets.h) -> running the built-in demo");
  }
  startMode(!haveWifi);
}

void loop() {
  static uint32_t lastSeq = 0;
  static VehicleObs local[MAX_OBS];
  uint32_t now = millis();
  uint32_t frameStart = now;

  handleButton(now);
  while (Serial.available()) {
    char c = Serial.read();
    if (c == 's') printStatus();
    else if (c == 'd') startMode(!demoMode);
    else if (c == 't') wiringTest();
  }

  if (demoMode) {
    static VehicleObs dbuf[Demo::MAX_OBS];
    uint32_t ts = 0;
    int n = demo.step(now, dbuf, ts);
    if (n >= 0) tracker.ingest(dbuf, n, ts, now);
  } else if (snap.seq != lastSeq) {
    int n;
    uint32_t ts, arrival;
    xSemaphoreTake(snapMutex, portMAX_DELAY);
    n = snap.n;
    ts = snap.feedTs;
    arrival = snap.arrivalMs;
    lastSeq = snap.seq;
    memcpy(local, snap.obs, sizeof(VehicleObs) * n);
    xSemaphoreGive(snapMutex);
    tracker.ingest(local, n, ts, arrival);
    Serial.printf("[feed] %d link vehicles, %d tracked\n", tracker.lastAccepted, tracker.activeTrains());
  }

  if (!demoMode && (tracker.lastFeedMs == 0 || now - tracker.lastFeedMs > OFFLINE_AFTER_MS))
    tracker.renderOffline(now, frame);
  else
    tracker.render(now, frame);
  show(frame);

  uint32_t used = millis() - frameStart;
  if (used < 25) delay(25 - used);                 // ~35-40 frames per second
}
