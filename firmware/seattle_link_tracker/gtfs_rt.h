// ============================================================================================
// gtfs_rt.h - minimal streaming decoder for GTFS-realtime "VehiclePositions" feeds.
//
// GTFS-realtime is a protobuf format.  Rather than pull in a protobuf library (and generated code),
// this reads exactly the handful of fields the tracker needs straight off the byte stream, one
// FeedEntity at a time, so memory use stays tiny no matter how many buses are in the feed.
//
//   FeedMessage        1 header (FeedHeader)            2 entity (FeedEntity, repeated)
//   FeedHeader         3 timestamp (varint, POSIX seconds)
//   FeedEntity         1 id   4 vehicle (VehiclePosition)
//   VehiclePosition    1 trip (TripDescriptor)  2 position  5 timestamp  8 vehicle (VehicleDescriptor)
//   TripDescriptor     1 trip_id   5 route_id
//   Position           1 latitude (float)   2 longitude (float)
//   VehicleDescriptor  1 id
//
// No Arduino dependencies - the same file is compiled by the host-side test in firmware/test/.
// ============================================================================================
#pragma once
#include <stdint.h>
#include <string.h>

struct VehicleObs {
  char     vehicle[20];   // vehicle id, e.g. "630.617006"
  char     route[12];     // route_id, e.g. "100479" (1 Line) or "2LINE"
  char     tripTail[10];  // text after the last '_' of trip_id; encodes the direction ("1067", "2076", ...)
  uint32_t tripHash;      // FNV-1a hash of the whole trip_id (to notice a vehicle starting a new trip)
  float    lat, lon;
  uint32_t timestamp;     // POSIX seconds of the GPS fix
  bool     hasPos;
  bool     hasTrip;
};

namespace gtfsrt {

struct Cursor {
  const uint8_t* p;
  const uint8_t* end;
  bool ok() const { return p <= end; }
  bool more() const { return p < end; }
};

static inline bool varint(Cursor& c, uint64_t& out) {
  out = 0;
  for (int shift = 0; shift < 64; shift += 7) {
    if (c.p >= c.end) return false;
    uint8_t b = *c.p++;
    out |= (uint64_t)(b & 0x7F) << shift;
    if (!(b & 0x80)) return true;
  }
  return false;
}

// Skip a field of the given wire type (value already positioned after the tag).
static inline bool skip(Cursor& c, uint32_t wire) {
  uint64_t v;
  switch (wire) {
    case 0: return varint(c, v);
    case 1: if (c.end - c.p < 8) return false; c.p += 8; return true;
    case 2: if (!varint(c, v) || (uint64_t)(c.end - c.p) < v) return false; c.p += v; return true;
    case 5: if (c.end - c.p < 4) return false; c.p += 4; return true;
    default: return false;
  }
}

static inline bool lenDelimited(Cursor& c, Cursor& sub) {
  uint64_t n;
  if (!varint(c, n) || (uint64_t)(c.end - c.p) < n) return false;
  sub.p = c.p;
  sub.end = c.p + n;
  c.p += n;
  return true;
}

static inline float f32(const uint8_t* p) {
  uint32_t u = (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
  float f;
  memcpy(&f, &u, 4);
  return f;
}

static inline void copyStr(char* dst, size_t cap, const uint8_t* src, size_t n) {
  if (n >= cap) n = cap - 1;
  memcpy(dst, src, n);
  dst[n] = 0;
}

static inline void parseTrip(Cursor c, VehicleObs& v) {
  while (c.more()) {
    uint64_t tag;
    if (!varint(c, tag)) return;
    uint32_t field = (uint32_t)(tag >> 3), wire = (uint32_t)(tag & 7);
    if (wire == 2 && (field == 1 || field == 5)) {
      Cursor s;
      if (!lenDelimited(c, s)) return;
      size_t n = (size_t)(s.end - s.p);
      if (field == 5) {
        copyStr(v.route, sizeof v.route, s.p, n);
      } else {  // trip_id
        uint32_t h = 2166136261u;
        for (size_t i = 0; i < n; i++) { h ^= s.p[i]; h *= 16777619u; }
        v.tripHash = h;
        size_t tail = n;                       // find the text after the last '_'
        while (tail > 0 && s.p[tail - 1] != '_') tail--;
        copyStr(v.tripTail, sizeof v.tripTail, s.p + tail, n - tail);
        v.hasTrip = true;
      }
    } else if (!skip(c, wire)) {
      return;
    }
  }
}

static inline void parsePosition(Cursor c, VehicleObs& v) {
  bool la = false, lo = false;
  while (c.more()) {
    uint64_t tag;
    if (!varint(c, tag)) return;
    uint32_t field = (uint32_t)(tag >> 3), wire = (uint32_t)(tag & 7);
    if (wire == 5 && (field == 1 || field == 2)) {
      if (c.end - c.p < 4) return;
      float f = f32(c.p);
      c.p += 4;
      if (field == 1) { v.lat = f; la = true; } else { v.lon = f; lo = true; }
    } else if (!skip(c, wire)) {
      return;
    }
  }
  v.hasPos = la && lo;
}

static inline void parseVehicleDesc(Cursor c, VehicleObs& v) {
  while (c.more()) {
    uint64_t tag;
    if (!varint(c, tag)) return;
    uint32_t field = (uint32_t)(tag >> 3), wire = (uint32_t)(tag & 7);
    if (wire == 2 && field == 1) {
      Cursor s;
      if (!lenDelimited(c, s)) return;
      copyStr(v.vehicle, sizeof v.vehicle, s.p, (size_t)(s.end - s.p));
    } else if (!skip(c, wire)) {
      return;
    }
  }
}

static inline bool parseVehiclePosition(Cursor c, VehicleObs& v) {
  while (c.more()) {
    uint64_t tag;
    if (!varint(c, tag)) return false;
    uint32_t field = (uint32_t)(tag >> 3), wire = (uint32_t)(tag & 7);
    Cursor s;
    if (wire == 2 && field == 1) {
      if (!lenDelimited(c, s)) return false;
      parseTrip(s, v);
    } else if (wire == 2 && field == 2) {
      if (!lenDelimited(c, s)) return false;
      parsePosition(s, v);
    } else if (wire == 0 && field == 5) {
      uint64_t t;
      if (!varint(c, t)) return false;
      v.timestamp = (uint32_t)t;
    } else if (wire == 2 && field == 8) {
      if (!lenDelimited(c, s)) return false;
      parseVehicleDesc(s, v);
    } else if (!skip(c, wire)) {
      return false;
    }
  }
  return true;
}

// Parse one FeedEntity.  Returns true and fills `v` if it carries a vehicle position.
static inline bool parseEntity(Cursor c, VehicleObs& v) {
  memset(&v, 0, sizeof v);
  bool got = false;
  while (c.more()) {
    uint64_t tag;
    if (!varint(c, tag)) return false;
    uint32_t field = (uint32_t)(tag >> 3), wire = (uint32_t)(tag & 7);
    if (wire == 2 && field == 4) {
      Cursor s;
      if (!lenDelimited(c, s)) return false;
      got = parseVehiclePosition(s, v);
    } else if (!skip(c, wire)) {
      return false;
    }
  }
  return got && v.hasPos;
}

// ---------------------------------------------------------------------------------------------
// Streaming reader.  `Source` must provide:  bool readByte(uint8_t& b);   (false = end / timeout)
// ---------------------------------------------------------------------------------------------
template <typename Source>
static inline bool readVarint(Source& src, uint64_t& out, size_t& consumed) {
  out = 0;
  for (int shift = 0; shift < 64; shift += 7) {
    uint8_t b;
    if (!src.readByte(b)) return false;
    consumed++;
    out |= (uint64_t)(b & 0x7F) << shift;
    if (!(b & 0x80)) return true;
  }
  return false;
}

// Decode a whole FeedMessage from `src`.  `onVehicle(const VehicleObs&)` is called for every vehicle
// entity.  `headerTs` receives the feed's own timestamp.  Returns false if the stream was malformed or
// cut off (callers should then discard the partial snapshot).
template <typename Source, typename Fn>
static bool parseFeed(Source& src, uint32_t& headerTs, Fn onVehicle, uint32_t* entityCount = nullptr) {
  static const size_t kMaxEntity = 640;
  uint8_t buf[kMaxEntity];
  headerTs = 0;
  uint32_t entities = 0;
  for (;;) {
    uint8_t first;
    if (!src.readByte(first)) break;            // clean end of stream between fields
    uint64_t tag = first & 0x7F;
    size_t used = 1;
    if (first & 0x80) {
      uint64_t rest = 0;
      // continue reading the tag varint
      for (int shift = 7; shift < 64; shift += 7) {
        uint8_t b;
        if (!src.readByte(b)) return false;
        rest |= (uint64_t)(b & 0x7F) << shift;
        used++;
        if (!(b & 0x80)) break;
      }
      tag |= rest;
    }
    uint32_t field = (uint32_t)(tag >> 3), wire = (uint32_t)(tag & 7);
    if (wire == 2) {
      uint64_t len;
      size_t c = 0;
      if (!readVarint(src, len, c)) return false;
      if (len <= kMaxEntity && (field == 1 || field == 2)) {
        for (uint64_t i = 0; i < len; i++)
          if (!src.readByte(buf[i])) return false;
        Cursor cur{buf, buf + len};
        if (field == 1) {                       // header: find timestamp (field 3)
          while (cur.more()) {
            uint64_t t;
            if (!varint(cur, t)) break;
            uint32_t f = (uint32_t)(t >> 3), w = (uint32_t)(t & 7);
            if (w == 0 && f == 3) { uint64_t ts; if (varint(cur, ts)) headerTs = (uint32_t)ts; }
            else if (!skip(cur, w)) break;
          }
        } else {
          VehicleObs v;
          entities++;
          if (parseEntity(cur, v)) onVehicle(v);
        }
      } else {                                   // oversized / uninteresting: discard bytes
        for (uint64_t i = 0; i < len; i++) {
          uint8_t dump;
          if (!src.readByte(dump)) return false;
        }
      }
    } else if (wire == 0) {
      uint64_t v;
      size_t c = 0;
      if (!readVarint(src, v, c)) return false;
    } else if (wire == 1) {
      uint8_t d;
      for (int i = 0; i < 8; i++) if (!src.readByte(d)) return false;
    } else if (wire == 5) {
      uint8_t d;
      for (int i = 0; i < 4; i++) if (!src.readByte(d)) return false;
    } else {
      return false;                              // groups etc. are not valid here
    }
  }
  if (entityCount) *entityCount = entities;
  return true;
}

}  // namespace gtfsrt
