"""One-off: precompute the public routing demo with road geometry.

Runs atyrau-12 and atyrau-25 through the current model (P as the Stage 7 autonomous
method P_fast + R&R + 2-opt, B1, B0 and control C)
exactly as ``services.routing_demo.compute`` does on the server, then fetches the
street geometry of every leg (depot -> stop -> ... -> depot) from OSRM so the map
can draw trips along the streets of Atyrau. Optimisation is unchanged: it runs on
the model's own matrix (straight line x detour factor + metric closure). The road
geometry is only drawn; a leg OSRM does not answer stays a straight segment.

No 2GIS calls. The scenario points are fictional. From the repository root:

    uv run --no-project --python 3.11 --with-requirements requirements-test.txt \\
        python scripts/precompute_demo.py

Commit the resulting ``app/static/data/routing_demo_cache.json``. Re-run after
any change to the vendored model or stage7_lib, the scenarios or ROUTING_DETOUR_FACTOR: the
server ignores a file made for another model version and computes live.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import vendor  # noqa: E402
from config import settings  # noqa: E402
from services import routing_demo  # noqa: E402

DEFAULT_OSRM = "https://router.project-osrm.org"
REQUEST_INTERVAL_S = 1.1  # public OSRM demo server: at most one request per second
TIMEOUT_S = 15.0
ATTEMPTS = 3
SIMPLIFY_TOLERANCE_M = 4.0
DIGITS = 5  # ~1 m
METHODS = ("P", "B1", "B0")


def _xy(point, origin):
    lat0 = math.radians(origin[0])
    return ((point[1] - origin[1]) * 111_320 * math.cos(lat0), (point[0] - origin[0]) * 110_540)


def simplify(points: list, tolerance_m: float = SIMPLIFY_TOLERANCE_M) -> list:
    """Douglas-Peucker in local metres; keeps both ends."""
    if len(points) < 3:
        return points
    xy = [_xy(p, points[0]) for p in points]
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        (ax, ay), (bx, by) = xy[first], xy[last]
        length = math.hypot(bx - ax, by - ay)
        worst, index = 0.0, None
        for i in range(first + 1, last):
            px, py = xy[i]
            if length == 0:
                distance = math.hypot(px - ax, py - ay)
            else:
                distance = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / length
            if distance > worst:
                worst, index = distance, i
        if index is not None and worst > tolerance_m:
            keep[index] = True
            stack += [(first, index), (index, last)]
    return [p for p, k in zip(points, keep) if k]


class LegFetcher:
    """Road geometry for one directed leg, at most one OSRM request per leg."""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(timeout=TIMEOUT_S, headers={"User-Agent": "qosyu-demo-precompute/1.0"})
        self.legs: dict[tuple, list | None] = {}
        self.last_request = 0.0

    def _request(self, a, b) -> list | None:
        url = f"{self.base_url}/route/v1/driving/{a[1]:.6f},{a[0]:.6f};{b[1]:.6f},{b[0]:.6f}"
        params = {"overview": "full", "geometries": "geojson", "steps": "false", "alternatives": "false"}
        for attempt in range(ATTEMPTS):
            wait = self.last_request + REQUEST_INTERVAL_S * (1 + attempt) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last_request = time.monotonic()
            try:
                response = self.client.get(url, params=params)
            except httpx.HTTPError as exc:
                print(f"  OSRM {type(exc).__name__}, attempt {attempt + 1}", file=sys.stderr)
                continue
            if response.status_code == 429 or response.status_code >= 500:
                print(f"  OSRM HTTP {response.status_code}, attempt {attempt + 1}", file=sys.stderr)
                continue
            try:
                body = response.json()
                coordinates = body["routes"][0]["geometry"]["coordinates"] if body.get("code") == "Ok" else None
            except (ValueError, KeyError, IndexError, TypeError):
                coordinates = None
            if not coordinates:
                print(f"  OSRM gave no route (HTTP {response.status_code})", file=sys.stderr)
                return None
            return [[lat, lon] for lon, lat in coordinates]
        return None

    def leg(self, a, b) -> tuple[list, bool]:
        """(points from a to b, True if along roads). Snapped ends are joined to the real points."""
        key = (a, b)
        if key not in self.legs:
            road = self._request(a, b)
            self.legs[key] = None if road is None else simplify([list(a), *road, list(b)])
        road = self.legs[key]
        if road is None:
            return [list(a), list(b)], False
        return road, True


def with_roads(data: dict, fetcher: LegFetcher) -> dict:
    depot = (data["scenario"]["depot"]["lat"], data["scenario"]["depot"]["lon"])
    point = {r["id"]: (r["lat"], r["lon"]) for r in data["requests"]}
    road_legs = straight_legs = 0
    for method in METHODS:
        trip_list = (data["methods"].get(method) or {}).get("trips") or []
        for trip in trip_list:
            stops = [depot, *(point[i] for i in trip["stops"]), depot]
            path: list = []
            for a, b in zip(stops, stops[1:]):
                leg, along_roads = fetcher.leg(a, b)
                road_legs += along_roads
                straight_legs += not along_roads
                path += leg[1:] if path else leg
            trip["path"] = [[round(lat, DIGITS), round(lon, DIGITS)] for lat, lon in path]
    methodology = data["methodology"]
    methodology["geometry"] = "PRECOMPUTED_ROAD_GEOMETRY" if road_legs else "SCHEMATIC_STRAIGHT_SEGMENTS"
    methodology["geometry_source"] = {
        "provider": "OSRM", "data": "OpenStreetMap contributors (ODbL)",
        "legs_total": road_legs + straight_legs, "legs_road": road_legs, "legs_straight": straight_legs,
        "drawing_only": True,
    }
    if road_legs:
        methodology["notes"] = {**methodology["notes"], "distances": routing_demo.NOTE_DISTANCES_ROADS_RU}
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--osrm", default=DEFAULT_OSRM, help="OSRM base URL (default: public demo server)")
    parser.add_argument("--out", type=Path, default=routing_demo.CACHE_PATH)
    args = parser.parse_args()

    fetcher = LegFetcher(args.osrm)
    scenarios = {}
    for scenario_id in routing_demo.SCENARIOS:
        print(f"{scenario_id}: running P (P_fast + R&R + 2-opt), B1, B0, C ...")
        data = routing_demo.compute(scenario_id)
        scenarios[scenario_id] = with_roads(data, fetcher)
        source = data["methodology"]["geometry_source"]
        print(f"{scenario_id}: P {data['methods']['P']['distance_m']} m; legs along roads "
              f"{source['legs_road']}/{source['legs_total']}")
    payload = {
        "format": routing_demo.CACHE_FORMAT,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "vendor_manifest_sha256": vendor.manifest_digest(),
        "stage7_lib_sha256": vendor.stage7_digest(),
        "detour_factor": settings.ROUTING_DETOUR_FACTOR,
        "geometry_provider": args.osrm,
        "scenarios": scenarios,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Wrote {args.out} ({args.out.stat().st_size // 1024} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
