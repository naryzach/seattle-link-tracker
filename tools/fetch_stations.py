#!/usr/bin/env python
"""
Print the Link station list (names + mean platform coordinates, in line order) from Sound Transit's OneBusAway API.

    python tools/fetch_stations.py [API_KEY]

Use it to check hardware/link_layout.py against the live system - for example after a new infill station opens
(Pinehurst opened on 2026-09-30).  The output is directly comparable with the `_S` table in link_layout.py.
"""
import json
import sys
import urllib.request

KEY = sys.argv[1] if len(sys.argv) > 1 else "TEST"
BASE = "https://api.pugetsound.onebusaway.org/api/where/stops-for-route/40_{}.json?key=%s&includePolylines=false" % KEY
ROUTES = {"1 Line": "100479", "2 Line": "2LINE"}


def fetch(route_id: str) -> dict:
    with urllib.request.urlopen(BASE.format(route_id), timeout=30) as r:
        return json.load(r)["data"]


def main() -> None:
    seen = {}
    for label, rid in ROUTES.items():
        data = fetch(rid)
        stops = {s["id"]: s for s in data["references"]["stops"]}
        group = data["entry"]["stopGroupings"][0]["stopGroups"][0]          # direction 0, ordered
        order = []
        for sid in group["stopIds"]:
            s = stops[sid]
            if s["name"] not in order:
                order.append(s["name"])
        print(f"\n{label}: {len(order)} stations (as ordered by the API; direction 0 = {group['name']['name']})")
        for name in order:
            pts = [(stops[i]["lat"], stops[i]["lon"]) for i in group["stopIds"] if stops[i]["name"] == name]
            lat = sum(p[0] for p in pts) / len(pts)
            lon = sum(p[1] for p in pts) / len(pts)
            seen[name] = (lat, lon)
            print(f'  ("{name}", {lat:.5f}, {lon:.5f}),')
    print(f"\n{len(seen)} distinct stations across both lines")


if __name__ == "__main__":
    main()
