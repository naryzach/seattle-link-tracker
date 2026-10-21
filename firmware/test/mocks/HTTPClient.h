#pragma once
#include "WiFiClientSecure.h"
class HTTPClient {
 public:
  void setConnectTimeout(int) {}
  void setTimeout(int) {}
  void useHTTP10(bool) {}
  bool begin(WiFiClient&, String, uint16_t, String = "/", bool = false) { return false; }
  void addHeader(const String&, const String&) {}
  int GET() { return -1; }
  int getSize() { return -1; }
  WiFiClient* getStreamPtr() { return &c; }
  void end() {}
 private:
  WiFiClient c;
};
