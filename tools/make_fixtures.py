#!/usr/bin/env python
"""
Turn the recorded Link polls (samples/link_vehicle_polls_*.jsonl) into proper GTFS-realtime FeedMessage
files (samples/polls/poll_N.pb) so the C++ tracker test can replay a real sequence of feeds.

The encoder below writes exactly the protobuf fields the firmware parser reads (and a few it must skip).
"""
import glob
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(HERE, "..", "samples")


def varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def tag(field: int, wire: int) -> bytes:
    return varint((field << 3) | wire)


def ld(field: int, payload: bytes) -> bytes:
    return tag(field, 2) + varint(len(payload)) + payload


def s(field: int, text: str) -> bytes:
    return ld(field, text.encode())


def f32(field: int, v: float) -> bytes:
    return tag(field, 5) + struct.pack("<f", v)


def entity(i: int, v: dict) -> bytes:
    trip = s(1, v["trip"]) + s(5, v["route"])
    pos = f32(1, v["lat"]) + f32(2, v["lon"])
    vp = ld(1, trip) + ld(2, pos) + tag(5, 0) + varint(v["ts"]) + ld(8, s(1, v["veh"]))
    return s(1, str(i)) + ld(4, vp)


def feed(header_ts: int, vehicles: list) -> bytes:
    header = s(1, "2.0") + tag(2, 0) + varint(0) + tag(3, 0) + varint(header_ts)
    out = ld(1, header)
    for i, v in enumerate(vehicles, 1):
        out += ld(2, entity(i, v))
    return out


def main() -> None:
    src = sorted(glob.glob(os.path.join(SAMPLES, "link_vehicle_polls_*.jsonl")))[0]
    os.makedirs(os.path.join(SAMPLES, "polls"), exist_ok=True)
    rows = [json.loads(l) for l in open(src, encoding="utf8")]
    for n, r in enumerate(rows):
        data = feed(int(r["t"]), r["v"])
        with open(os.path.join(SAMPLES, "polls", f"poll_{n}.pb"), "wb") as f:
            f.write(data)
    print(f"wrote {len(rows)} feeds ({len(rows[0]['v'])} link vehicles in the first) to samples/polls/")


if __name__ == "__main__":
    main()
