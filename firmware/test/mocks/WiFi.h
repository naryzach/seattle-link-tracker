#pragma once
#include "Arduino.h"
#define WL_CONNECTED 3
#define WIFI_STA 1
struct IPAddress { String toString() const { return String("0.0.0.0"); } };
class WiFiClient {
 public:
  int available() { return 0; }
  bool connected() { return false; }
  int read() { return -1; }
};
struct WiFiMock {
  int status() { return 0; }
  void disconnect() {}
  void begin(const char*, const char*) {}
  void mode(int) {}
  void setAutoReconnect(bool) {}
  IPAddress localIP() { return IPAddress(); }
};
extern WiFiMock WiFi;
