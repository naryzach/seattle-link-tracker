// Compiles the real sketch (seattle_link_tracker.ino) against minimal Arduino/ESP32 mocks and runs it in demo
// mode for a while: catches typos, type errors and logic crashes without needing the ESP32 toolchain.
// NOTE: this checks the sketch against *assumed* API shapes (see mocks/); the authoritative compile is Arduino IDE.
#define _CRT_SECURE_NO_WARNINGS
#include "mocks/Arduino.h"
#include "mocks/freertos_mock.h"
uint32_t g_clock_ms = 0;
SerialMock Serial;
#include "mocks/WiFi.h"
WiFiMock WiFi;
#include "../seattle_link_tracker/seattle_link_tracker.ino"

int main() {
  setup();
  int lastLit = 0;
  for (int i = 0; i < 4000; i++) {          // ~100 simulated seconds at 25 ms/frame
    loop();
    int lit = 0;
    for (int s = 0; s < STRING_COUNT; s++)
      for (int j = 0; j < STRING_LEN[s]; j++) {
        const uint8_t* p = &strips[s]->px[j * 3];
        lit += (p[0] + p[1] + p[2]) > 30;
      }
    lastLit = lit;
  }
  printf("sketch ran 4000 frames in demo mode; %d LEDs clearly lit in the last frame; %d trains tracked\n", lastLit,
         tracker.activeTrains());
  return (lastLit >= 8 && tracker.activeTrains() == 10) ? 0 : 1;
}
