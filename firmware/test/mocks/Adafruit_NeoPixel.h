#pragma once
#include "Arduino.h"
#include <vector>
typedef uint16_t neoPixelType;
#define NEO_GRB 0x06
#define NEO_KHZ800 0x0000
class Adafruit_NeoPixel {
 public:
  Adafruit_NeoPixel(uint16_t n, int16_t p, neoPixelType t) : n_(n), pin_(p), px(n * 3, 0) { (void)t; }
  void begin() {}
  void clear() { std::fill(px.begin(), px.end(), 0); }
  void show() { shows++; }
  void setPixelColor(uint16_t i, uint8_t r, uint8_t g, uint8_t b) { if (i < n_) { px[i*3]=r; px[i*3+1]=g; px[i*3+2]=b; } }
  std::vector<uint8_t> px;
  int shows = 0;
 private:
  uint16_t n_;
  int16_t pin_;
};
