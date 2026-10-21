#!/usr/bin/env python
"""
Record real GTFS-realtime vehicle-position feeds for replay in the firmware test.

    python tools/capture_feed.py [--count 8] [--gap 25] [--key TEST] [--out samples/captured]

Saves every raw feed as <out>/poll_N.pb.  Then run firmware/test/run_tests.ps1 (it replays samples/polls/*.pb) -
copy your captures there to test against a different day, e.g. a weekday, to check the trip-id direction hint.
"""
import argparse
import os
import time
import urllib.request

URL = "https://api.pugetsound.onebusaway.org/api/gtfs_realtime/vehicle-positions-for-agency/40.pb?key={}"

ap = argparse.ArgumentParser()
ap.add_argument("--count", type=int, default=8)
ap.add_argument("--gap", type=float, default=25.0, help="seconds between polls")
ap.add_argument("--key", default="TEST")
ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "samples", "captured"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
for n in range(args.count):
    data = urllib.request.urlopen(URL.format(args.key), timeout=30).read()
    path = os.path.join(args.out, f"poll_{n}.pb")
    with open(path, "wb") as f:
        f.write(data)
    print(f"saved {path} ({len(data)} bytes)")
    if n + 1 < args.count:
        time.sleep(args.gap)
