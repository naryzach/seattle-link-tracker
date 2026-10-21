// Minimal stand-ins for the Arduino-ESP32 API so the sketch can be compile-checked and smoke-run on a PC.
// They encode the API shapes the sketch assumes; the real build uses the real ESP32 core.
#pragma once
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <string>

#define INPUT_PULLUP 2
#define LOW 0
#define HIGH 1
#define D0 0
#define D1 1
#define D2 2
#define D8 8

extern uint32_t g_clock_ms;
inline unsigned long millis() { return g_clock_ms; }
inline void delay(unsigned long ms) { g_clock_ms += (uint32_t)ms; }
inline void pinMode(int, int) {}
inline int digitalRead(int) { return HIGH; }

struct SerialMock {
  void begin(unsigned long) {}
  void println(const char* s) { printf("%s\n", s); }
  int printf(const char* fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    int n = vprintf(fmt, ap);
    va_end(ap);
    return n;
  }
  int available() { return 0; }
  int read() { return -1; }
};
extern SerialMock Serial;

class String : public std::string {
 public:
  String() {}
  String(const char* s) : std::string(s) {}
};
