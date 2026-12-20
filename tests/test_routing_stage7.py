"""Stage 7 (P_fast + R&R + 2-opt) inside the web backend: vendored library, demo, recycler route.

No database, no network and no 2GIS quota: OSRM and drawing providers are mocked.
Fixtures in ``tests/fixtures/stage7`` are two Stage 4 instances copied byte for byte from
``QOSYU_Research_Stage4_v1_1.zip`` (hashes in ``SHA256SUMS`` = lines of the archive manifest).
"""
import hashlib
import math
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

import vendor
from config import settings
from services import geo, routing_demo, routing_model as rm

DEPOT = (47.1167, 51.8833)
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "stage7"
C_ONLY = "datasets/final-main/final-main__N25__SPARSE__rep5__WINDOWS_TIGHT"  # the C_ONLY instance of Stage 4
UNREPAIRED = "datasets/ablation/ablation__N50__SPARSE__rep1__STRESS"  # R&R does not unstick it (Stage 7 report)


def request(i, lat, lon, kg=30.0, window=(None, None)):
    return SimpleNamespace(id=i, latitude=lat, longitude=lon, weight_kg=kg,
                           pickup_from_min=window[0], pickup_to_min=window[1])


def city(n, seed=1, kg=(10, 60), spread=(0.03, 0.05)):
    rng = random.Random(seed)
    return [request(i, DEPOT[0] + rng.uniform(-spread[0], spread[0]), DEPOT[1] + rng.uniform(-spread[1], spread[1]),
                    kg=float(rng.randint(*kg))) for i in range(1, n + 1)]


def visits(solution):
    return sorted(rid for route in solution.routes for rid in route.request_ids)


def frozen_instance(name):
    from qosyu_research.io.storage import load_instance

    return load_instance(FIXTURES / name / "instance.json")


def one_way_matrices(points, seed=3):
    """Directed road-like matrices: estimate x 1.35 plus a one-way detour on some arcs."""
    rng = random.Random(seed)
    base, _ = rm.road_estimate_matrices(points, 1.35)
    n = len(points)
    distance = [[0 if i == j else base[i][j] + (rng.choice((0, 0, 400, 900)) if i < j else 0) for j in range(n)]
                for i in range(n)]
    duration = [[math.ceil(d * 3.6 / 25) for d in row] for row in distance]
    d, t = rm.metric_closure(distance, duration)
    return rm.Matrices(d, t, rm.MATRIX_OSRM)


def reference_closure(distance, duration):
    """The previous pure-Python triple loop, kept as the specification."""
    d = [list(row) for row in distance]
    t = [list(row) for row in duration]
    n = len(d)
    for k in range(n):
        for i in range(n):
            for j in range(n):
                via = (d[i][k] + d[k][j], t[i][k] + t[k][j])
                if via < (d[i][j], t[i][j]):
                    d[i][j], t[i][j] = via
    return tuple(tuple(row) for row in d), tuple(tuple(row) for row in t)


class VendoredStage7Tests(unittest.TestCase):
    def test_library_is_byte_identical_to_the_stage7_evidence(self):
        digest = hashlib.sha256(vendor.STAGE7_LIB.read_bytes()).hexdigest()
        self.assertEqual(digest, "b6aabc0d8da7352f8410ca6a464b9a1519b06cabb6707045c749b438a6404cbc")
        self.assertEqual(digest, vendor.STAGE7_LIB_SHA256)
        lib = vendor.load_stage7()
        for name in ("construct_fast", "RuinRecreate", "local_search_fast", "FastData", "Fallback"):
            self.assertTrue(hasattr(lib, name), name)
        self.assertEqual(vendor.manifest_problems(), [])  # frozen Stage 4 package untouched

    def test_a_changed_library_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            changed = Path(folder) / "stage7_lib.py"
            changed.write_bytes(vendor.STAGE7_LIB.read_bytes() + b"\n# edited\n")
            saved = sys.modules.pop("stage7_lib", None)
            try:
                with patch.object(vendor, "STAGE7_LIB", changed), self.assertRaises(ImportError):
                    vendor.load_stage7()
                self.assertNotIn("stage7_lib", sys.modules)
            finally:
                if saved is not None:
                    sys.modules["stage7_lib"] = saved

    def test_fixtures_are_the_archived_stage4_instances(self):
        for line in (FIXTURES / "SHA256SUMS").read_text(encoding="ascii").splitlines():
            digest, path = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((FIXTURES / path).read_bytes()).hexdigest(), digest, path)


class MatrixTests(unittest.TestCase):
    def test_vectorised_closure_equals_the_triple_loop(self):
        for seed in range(6):
            rng = random.Random(seed)
            n = rng.randint(2, 14)
            distance = [[0 if i == j else rng.randint(1, 5000) for j in range(n)] for i in range(n)]
            duration = [[0 if i == j else rng.choice((d // 8, d // 7 + 3)) for j, d in enumerate(row)]
                        for i, row in enumerate(distance)]
            self.assertEqual(rm.metric_closure(distance, duration), reference_closure(distance, duration), seed)

    def test_osrm_table_becomes_directed_integer_matrices(self):
        table = {"distances": [[0, 1000.2, 2500], [1300, 0, 900.5], [2600, 1000, 0.4]],
                 "durations": [[0, 100, 260.1], [140, 0, 95], [270, 110, 0]]}
        m = rm.osrm_matrices(table)
        self.assertEqual(m.source, rm.MATRIX_OSRM)
        self.assertEqual(m.distance_model, rm.OSRM_DISTANCE_MODEL)
        self.assertEqual(m.distance[0][1], 1001)            # rounded up to metres
        self.assertNotEqual(m.distance[0][1], m.distance[1][0])  # asymmetry is kept
        self.assertEqual(m.distance[2][2], 0)
        self.assertEqual(m.distance[0][2], 1902)            # closure: 0 -> 1 -> 2 is shorter than 2500
        for bad in (None, {}, {"distances": [[0, None], [1, 0]], "durations": [[0, 1], [1, 0]]},
                    {"distances": [[0, 1], [1, 0]], "durations": [[0, 1]]},
                    {"distances": [[0, -1], [1, 0]], "durations": [[0, 1], [1, 0]]}):
            self.assertIsNone(rm.osrm_matrices(bad), bad)


class OsrmTableTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.real_client = httpx.AsyncClient

    def client(self, handler):
        return lambda **kw: self.real_client(transport=httpx.MockTransport(handler), **kw)

    async def test_table_request_and_answer(self):
        seen = []

        def handler(req):
            seen.append(str(req.url))
            return httpx.Response(200, json={"code": "Ok", "distances": [[0, 5], [7, 0]], "durations": [[0, 1], [2, 0]]})

        with patch.object(geo.httpx, "AsyncClient", self.client(handler)):
            table = await geo.osrm_table([(47.1, 51.9), (47.2, 51.8)], "http://osrm.test/")
        self.assertEqual(table, {"distances": [[0, 5], [7, 0]], "durations": [[0, 1], [2, 0]]})
        self.assertEqual(seen, ["http://osrm.test/table/v1/driving/51.900000,47.100000;51.800000,47.200000"
                                "?annotations=distance,duration"])

    async def test_unavailable_or_unconfigured_osrm_gives_none(self):
        with patch.object(geo.httpx, "AsyncClient", self.client(lambda req: httpx.Response(503))):
            self.assertIsNone(await geo.osrm_table([(47.1, 51.9), (47.2, 51.8)], "http://osrm.test"))
        with patch.object(geo.httpx, "AsyncClient", self.client(lambda req: httpx.Response(200, json={"code": "NoTable"}))):
            self.assertIsNone(await geo.osrm_table([(47.1, 51.9), (47.2, 51.8)], "http://osrm.test"))
        self.assertIsNone(await geo.osrm_table([(47.1, 51.9), (47.2, 51.8)], ""))
        self.assertIsNone(await geo.osrm_table([(47.1, 51.9)] * 101, "http://osrm.test"))


class FastModelTests(unittest.TestCase):
    def assert_valid(self, instance, result, capacity_g):
        from qosyu_research.validation.direct import DirectValidator

        with rm._real_matrices_allowed(instance):  # production instances: real (non-planar) matrices
            self.assertTrue(DirectValidator(instance).validate_solution(result.solution).valid)
        self.assertEqual(visits(result.solution), sorted(instance.row_order[1:]))
        self.assertTrue(all(s.load_g <= capacity_g for s in result.solution.schedules))

    def test_demo_scenarios_fast_and_equal_to_frozen_p_without_2opt(self):
        for scenario_id in routing_demo.SCENARIOS:
            instance, _ = rm.build_instance(routing_demo.DEPOT, routing_demo.scenario_requests(scenario_id),
                                            rm.Fleet(capacity_kg=400))
            started = time.perf_counter()
            fast = rm.run_fast(instance, 10.0)
            wall = time.perf_counter() - started
            self.assert_valid(instance, fast, 400_000)
            self.assertEqual(fast.algorithm, "P_fast + R&R + 2-opt")
            self.assertLess(wall, 1.0, scenario_id)  # fractions of a second (Stage 7: N = 100 in 0.05 s)
            rs = rm.run_fast(instance, 10.0, two_opt=False)
            frozen = rm.run_methods(instance, {"P": 10.0})["P"][0]
            self.assertEqual(rs.solution.routes, frozen.solution.routes, scenario_id)  # Stage 7 equivalence
            self.assertLessEqual(fast.solution.total_distance_m, rs.solution.total_distance_m)
            print(f"\n  {scenario_id}: P_fast+R&R+2-opt {fast.solution.total_distance_m} m in {wall * 1000:.0f} ms; "
                  f"frozen P {frozen.solution.total_distance_m} m in {frozen.runtime_s * 1000:.0f} ms")

    def test_50_and_100_points_in_fractions_of_a_second(self):
        for n in (50, 100):
            requests = city(n, seed=n)
            instance, _ = rm.build_instance(DEPOT, requests, rm.Fleet(capacity_kg=400), service_s=rm.ZONE_SERVICE_S)
            started = time.perf_counter()
            fast = rm.run_fast(instance, 10.0)
            wall = time.perf_counter() - started
            self.assert_valid(instance, fast, 400_000)
            self.assertLess(wall, 2.0, n)
            print(f"\n  N={n}: {fast.solution.total_distance_m} m, {sum(1 for r in fast.solution.routes if r.request_ids)}"
                  f" trips, {wall * 1000:.0f} ms (construction {fast.construction_s * 1000:.0f} ms), "
                  f"moves {fast.move_types}, R&R {len(fast.rr_events)}")

    def test_asymmetric_matrix_is_used_as_directed(self):
        requests = city(20, seed=4)
        matrices = one_way_matrices([DEPOT] + [(r.latitude, r.longitude) for r in requests])
        d = matrices.distance
        self.assertTrue(any(d[i][j] != d[j][i] for i in range(len(d)) for j in range(len(d))))
        instance, _ = rm.build_instance(DEPOT, requests, rm.Fleet(capacity_kg=400), matrices=matrices,
                                        service_s=rm.ZONE_SERVICE_S)
        self.assertEqual(instance.metadata.distance_model, rm.OSRM_DISTANCE_MODEL)
        fast = rm.run_fast(instance, 10.0)  # 2-opt deltas are checked against exact directed lengths inside
        self.assert_valid(instance, fast, 400_000)
        index = {rid: i for i, rid in enumerate(instance.row_order)}
        reversed_differs = False
        for route, schedule in zip(fast.solution.routes, fast.solution.schedules):
            path = [0, *(index[rid] for rid in route.request_ids), 0]
            forward = sum(d[a][b] for a, b in zip(path, path[1:]))
            self.assertEqual(forward, schedule.distance_m)
            reversed_differs |= forward != sum(d[b][a] for a, b in zip(path, path[1:]))
        self.assertTrue(reversed_differs)

    def test_c_only_dead_end_is_repaired_by_ruin_and_recreate(self):
        from qosyu_research.algorithms.budget import Budget
        from qosyu_research.algorithms.common import Context
        from qosyu_research.algorithms.insertion import insertion_optimizer

        instance = frozen_instance(C_ONLY)
        frozen = insertion_optimizer(Context(instance, rm.model_config(), Budget(10.0)))
        self.assertIsNone(frozen.solution)  # frozen P: CONSTRUCTION_STUCK (24 of 25 placed)
        self.assertEqual(str(frozen.termination_reason), "CONSTRUCTION_STUCK")
        fast = rm.run_fast(instance, 10.0)
        self.assert_valid(instance, fast, instance.metadata.capacity_g)
        self.assertGreaterEqual(len(fast.rr_events), 1)
        self.assertEqual(len(visits(fast.solution)), 25)

    def test_dead_end_without_repair_is_model_unavailable(self):
        with self.assertRaises(rm.ModelUnavailable) as caught:
            rm.run_fast(frozen_instance(UNREPAIRED), 10.0)
        self.assertEqual(caught.exception.reason, "construction_stuck")

    def test_plan_rejected_by_direct_validator_is_never_returned(self):
        instance, _ = rm.build_instance(DEPOT, city(8, seed=5), rm.Fleet(capacity_kg=400))
        invalid = SimpleNamespace(valid=False, issues=["forced"])
        with patch("qosyu_research.validation.direct.DirectValidator.validate_solution", return_value=invalid), \
                self.assertRaises(rm.ModelUnavailable) as caught:
            rm.run_fast(instance, 10.0)
        self.assertIn(caught.exception.reason, ("invalid_solution", "model_error"))
        # Only the final check fails: the plan is refused, not shipped.
        from qosyu_research.validation import direct

        original = direct.DirectValidator

        class LastCheckFails(original):
            def validate_solution(self, solution):
                return invalid

        with patch.object(direct, "DirectValidator", LastCheckFails), self.assertRaises(rm.ModelUnavailable) as caught:
            rm.run_fast(instance, 10.0)
        self.assertEqual(caught.exception.reason, "invalid_solution")

    def test_timeout_and_busy_model(self):
        instance, _ = rm.build_instance(DEPOT, city(30, seed=6), rm.Fleet(capacity_kg=400))
        with self.assertRaises(rm.ModelUnavailable) as caught:
            rm.run_fast(instance, 0.0)
        self.assertEqual(caught.exception.reason, "timeout")
        with rm._MODEL_LOCK, self.assertRaises(rm.ModelUnavailable) as caught:
            rm.run_fast(instance, 1.0, lock_wait_s=0.01)
        self.assertEqual(caught.exception.reason, "busy")


class ZoneRoutePlannerTests(unittest.TestCase):
    def test_capacity_loading_unloading_and_windows(self):
        requests = city(12, seed=7, kg=(40, 90))
        requests[0].pickup_from_min, requests[0].pickup_to_min = 600, 660  # 10:00-11:00
        points = [DEPOT] + [(r.latitude, r.longitude) for r in requests]
        matrices = one_way_matrices(points)
        plan = rm.solve_zone_route(DEPOT, requests, matrices, 3.0, capacity_kg=200)
        total = sum(r.weight_kg for r in requests)
        self.assertGreaterEqual(len(plan["trips"]), math.ceil(total / 200))
        self.assertEqual(sorted(i for t in plan["trips"] for i in t["request_ids"]), [r.id for r in requests])
        row = {r.id: k + 1 for k, r in enumerate(requests)}
        for trip in plan["trips"]:
            self.assertLessEqual(trip["load_kg"], 200)
            path = [0, *(row[i] for i in trip["request_ids"]), 0]
            drive = sum(matrices.duration[a][b] for a, b in zip(path, path[1:]))
            self.assertEqual(trip["duration_s"], drive + 360 * len(trip["request_ids"]) + 600)
            if requests[0].id in trip["request_ids"]:
                start = trip["service_starts"][trip["request_ids"].index(requests[0].id)]
                self.assertTrue("10:00" <= start <= "10:54", start)  # loading ends inside the window
        self.assertEqual(plan["distance_m"], sum(t["distance_m"] for t in plan["trips"]))
        model = plan["model"]
        self.assertEqual((model["algorithm"], model["matrix_source"], model["validation"]),
                         ("P_fast + R&R + 2-opt", "osrm_table", "VALID"))
        self.assertEqual((model["service_s_per_stop"], model["unload_s"], model["capacity_kg"]), (360, 600, 200))
        self.assertIsNone(model["detour_factor"])
        self.assertEqual(model["stage7_lib_sha256"], vendor.STAGE7_LIB_SHA256)


class ZoneRouteEndpointTests(unittest.IsolatedAsyncioTestCase):
    """GET /recycler/zones/{id}/route with a mocked session; no database or network."""

    def setUp(self):
        from models import UserRole, WasteType

        self.requests = []
        for r in city(9, seed=11, kg=(60, 120)):
            r.waste_type, r.address, r.pickup_note = WasteType.CARDBOARD, f"Street {r.id}", None
            self.requests.append(r)
        self.zone = SimpleNamespace(id=7, request_ids=[r.id for r in self.requests], optimized_route=None,
                                    total_weight_kg=sum(r.weight_kg for r in self.requests))
        self.user = SimpleNamespace(id=1, role=UserRole.ADMIN)
        rows = [(r, f"Company {r.id}") for r in self.requests]
        self.db = SimpleNamespace(scalar=AsyncMock(return_value=self.zone),
                                  execute=AsyncMock(return_value=SimpleNamespace(all=lambda: rows)))
        base = one_way_matrices([DEPOT] + [(r.latitude, r.longitude) for r in self.requests])
        self.table = {"distances": [list(row) for row in base.distance],
                      "durations": [list(row) for row in base.duration]}

    async def call(self, table=None):
        from routers import recycler

        async def draw(depot, stops, order, osrm_url):
            return {"source": "osrm", "waypoint_order": list(order), "distance_meters": 1, "duration_seconds": 1,
                    "geometry": [list(depot)] + [list(stops[i]) for i in order] + [list(depot)]}

        old_route = AsyncMock(return_value={"source": "heuristic", "waypoint_order": list(range(len(self.requests))),
                                            "distance_meters": 5000, "duration_seconds": 3600,
                                            "geometry": [list(DEPOT)]})
        with patch.object(settings, "OSRM_BASE_URL", "http://osrm.test"), \
                patch.object(settings, "DGIS_API_KEY", ""), \
                patch.object(rm, "osrm_table", AsyncMock(return_value=table)) as osrm, \
                patch.object(recycler, "compute_route_with_order", side_effect=draw), \
                patch.object(recycler, "compute_route", old_route):
            result = await recycler.zone_route(7, DEPOT[0], DEPOT[1], self.db, self.user)
        return result, osrm, old_route

    async def test_model_route_on_the_osrm_matrix(self):
        route, osrm, old_route = await self.call(self.table)
        osrm.assert_awaited_once()
        old_route.assert_not_awaited()
        self.assertEqual((route["order_source"], route["matrix_source"], route["source"]),
                         ("qosyu_p_fast", "osrm_table", "osrm"))
        self.assertFalse(route["approximate"])
        self.assertIsNone(route["model_fallback_reason"])
        self.assertEqual(sorted(s["request_id"] for s in route["stops"]), [r.id for r in self.requests])
        self.assertEqual([s["order"] for s in route["stops"]], list(range(1, len(self.requests) + 1)))
        self.assertTrue(all(s["planned_at"] and s["trip"] >= 1 for s in route["stops"]))
        self.assertEqual(route["distance_km"], round(sum(t["distance_m"] for t in route["trips"]) / 1000, 1))
        self.assertTrue(all(t["load_kg"] <= settings.ROUTING_VEHICLE_CAPACITY_KG for t in route["trips"]))
        self.assertGreaterEqual(len(route["trips"]), math.ceil(self.zone.total_weight_kg / 400))
        self.assertEqual((route["service_minutes_per_stop"], route["unload_minutes"]), (6, 10))
        self.assertEqual(route["model"]["validation"], "VALID")
        self.assertEqual(route["model"]["algorithm"], "P_fast + R&R + 2-opt")
        self.assertEqual(route["geometry"][0], list(DEPOT))
        self.assertEqual(route["geometry"][-1], list(DEPOT))

    async def test_osrm_unavailable_uses_the_marked_straight_line_estimate(self):
        route, osrm, _ = await self.call(None)
        osrm.assert_awaited_once()
        self.assertEqual((route["order_source"], route["matrix_source"]), ("qosyu_p_fast", "haversine_x_detour"))
        self.assertEqual(route["model"]["distance_model"], rm.DISTANCE_MODEL)
        self.assertEqual(route["model"]["detour_factor"], settings.ROUTING_DETOUR_FACTOR)

    async def test_model_failures_fall_back_to_the_previous_route(self):
        for error in (rm.ModelUnavailable("construction_stuck"), rm.ModelUnavailable("invalid_solution"),
                      RuntimeError("unexpected")):
            with patch.object(rm, "run_fast", side_effect=error), self.assertLogs("qosyu.routing_model"):
                route, _, old_route = await self.call(self.table)
            old_route.assert_awaited_once()
            self.assertNotEqual(route["order_source"], "qosyu_p_fast")
            self.assertEqual(route["model_fallback_reason"],
                             getattr(error, "reason", "adapter_error"))
            self.assertEqual(len(route["stops"]), len(self.requests))

    async def test_kill_switch_keeps_the_old_behaviour(self):
        with patch.object(settings, "ROUTING_FAST_ROUTE", False):
            route, osrm, old_route = await self.call(self.table)
        osrm.assert_not_awaited()
        old_route.assert_awaited_once()
        self.assertEqual(route["model_fallback_reason"], "disabled")


class MemoryTests(unittest.TestCase):
    def test_process_memory_stays_far_below_512_mb(self):
        """Fresh interpreter: the whole app, the demo live path and a 100-point zone route."""
        script = r'''
import asyncio, resource, random
from types import SimpleNamespace
from main import app  # noqa: F401 - every router and service
from services import routing_demo, routing_model as rm
for name in routing_demo.SCENARIOS:
    routing_demo.compute(name)
rng = random.Random(1)
reqs = [SimpleNamespace(id=i, latitude=47.1167 + rng.uniform(-.03, .03), longitude=51.8833 + rng.uniform(-.05, .05),
                        weight_kg=float(rng.randint(10, 60)), pickup_from_min=None, pickup_to_min=None)
        for i in range(1, 100)]
plan, why = asyncio.run(rm.plan_zone_route((47.1167, 51.8833), reqs, ""))
assert why is None, why
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
'''
        app_dir = Path(__file__).resolve().parents[1] / "app"
        out = subprocess.run([sys.executable, "-c", script], cwd=app_dir, capture_output=True, text=True, timeout=300)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        peak_mb = int(out.stdout.strip().splitlines()[-1])
        print(f"\n  peak RSS of the app process with Stage 7 work: {peak_mb} MB")
        self.assertLess(peak_mb, 300)


if __name__ == "__main__":
    unittest.main()
