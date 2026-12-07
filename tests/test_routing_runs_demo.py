"""routing_runs statistics, /admin/routing-stats and the public routing-model demo.

SQLite in memory, no network and no 2GIS quota."""
import asyncio
import csv
import functools
import io
import json
import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

import vendor
from auth import create_access_token, get_password_hash
from config import settings
from database import get_db
from main import app
from models import RoutingRun, User, UserRole
from security import rate_limiter
from services import routing_demo, routing_model as rm
from services.routing_runs import CSV_COLUMNS, build_runs

DEPOT = (47.1167, 51.8833)


def request(i, lat, lon, kg=30.0):
    return SimpleNamespace(id=i, latitude=lat, longitude=lon, weight_kg=kg, pickup_from_min=None, pickup_to_min=None)


def zones_for(plans, first_id=100):
    return [SimpleNamespace(id=first_id + k) for k in range(len(plans))]


class BuildRunsTests(unittest.TestCase):
    def test_one_row_per_model_call_and_per_fallback_group_without_locations(self):
        requests = [request(i, 47.11 + i / 500, 51.88 + i / 400, kg=60) for i in range(1, 9)]
        requests.append(request(99, 47.12, 51.90, kg=500))  # heavier than a vehicle
        fleet = rm.Fleet(capacity_kg=400)
        plans = asyncio.run(rm.plan_zones(requests, fleet))
        rows = build_runs(plans, zones_for(plans), fleet)
        model = [r for r in rows if r.outcome == "model"]
        fallback = [r for r in rows if r.outcome == "fallback"]
        self.assertEqual(len(model), 1)  # one DBSCAN group, one model call, several zones
        self.assertEqual(len(fallback), 1)
        self.assertEqual(fallback[0].fallback_reason, "over_capacity")
        self.assertEqual(fallback[0].n_requests, 1)
        run = model[0]
        self.assertEqual(run.n_requests, 8)
        self.assertEqual(run.n_routes, len(run.zone_ids))
        self.assertEqual(sorted(run.zone_ids + fallback[0].zone_ids), [z.id for z in zones_for(plans)])
        self.assertEqual(run.epsilon, "1/10")
        self.assertEqual(run.vendor_manifest_sha256, vendor.manifest_digest())
        self.assertEqual(run.distance_model, rm.DISTANCE_MODEL)
        # Baselines on the same instance: B0 is never shorter than the pooled plan.
        self.assertGreaterEqual(run.b0_distance_m, run.distance_m)
        self.assertIsNotNone(run.b1_distance_m)
        self.assertGreater(run.duration_s, 0)
        columns = {c.name for c in RoutingRun.__table__.columns}
        self.assertFalse(columns & {"latitude", "longitude", "address", "company_name", "request_ids"})


class RoutingStatsApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        async with self.engine.begin() as conn:
            await conn.execute(text(f"ATTACH DATABASE ':memory:' AS {settings.DATABASE_SCHEMA}"))
            for model in (User, RoutingRun):
                await conn.run_sync(model.__table__.create)

        async def isolated_db():
            async with AsyncSession(self.engine, expire_on_commit=False) as db:
                yield db

        app.dependency_overrides[get_db] = isolated_db
        rate_limiter._local.clear()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
        async with AsyncSession(self.engine) as db:
            admin = User(email="admin@example.com", hashed_password=get_password_hash("AdminPass1"),
                         company_name="Admin", role=UserRole.ADMIN)
            recycler = User(email="rec@example.com", hashed_password=get_password_hash("RecPass123"),
                            company_name="Rec", role=UserRole.RECYCLER, is_approved=True)
            db.add_all([admin, recycler])
            db.add_all([
                RoutingRun(outcome="model", scenario_id="production-a", n_requests=10, n_routes=2,
                           total_weight_kg=500, runtime_ms=40, distance_m=30_000, duration_s=9_000,
                           b1_distance_m=40_000, b1_duration_s=10_000, b0_distance_m=90_000,
                           b0_duration_s=20_000, epsilon="1/10", zone_ids=[1, 2]),
                RoutingRun(outcome="model", scenario_id="production-b", n_requests=5, n_routes=1,
                           total_weight_kg=200, runtime_ms=20, distance_m=10_000, duration_s=3_000,
                           b1_distance_m=10_000, b1_duration_s=3_000, b0_distance_m=30_000,
                           b0_duration_s=8_000, epsilon="1/10", zone_ids=[3]),
                RoutingRun(outcome="fallback", fallback_reason="timeout", n_requests=3,
                           total_weight_kg=90, zone_ids=[4]),
            ])
            await db.commit()
            await db.refresh(admin)
            await db.refresh(recycler)
        self.admin = {"Authorization": f"Bearer {create_access_token(admin.id, 'admin')[0]}"}
        self.recycler = {"Authorization": f"Bearer {create_access_token(recycler.id, 'recycler')[0]}"}

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()

    async def test_admin_gets_pooled_statistics(self):
        response = await self.client.get("/admin/routing-stats", headers=self.admin)
        self.assertEqual(response.status_code, 200)
        stats = response.json()
        self.assertEqual((stats["runs"], stats["model_runs"], stats["fallback_runs"]), (3, 2, 1))
        self.assertEqual(stats["fallback_reasons"], {"timeout": 1})
        self.assertEqual(stats["requests_planned_by_model"], 15)
        self.assertEqual(stats["requests_in_fallback"], 3)
        # Pooled: (50 - 40) / 50 km against B1, (120 - 40) / 120 km against B0.
        self.assertEqual(stats["savings_vs"]["B1"]["distance_m"]["saved_pct"], 20.0)
        self.assertEqual(stats["savings_vs"]["B0"]["distance_m"]["saved_pct"], 66.67)
        self.assertEqual(stats["savings_vs"]["B1"]["runs"], 2)
        self.assertEqual(stats["runtime_ms"]["median"], 30)
        self.assertEqual(len(stats["latest"]), 3)
        self.assertEqual(stats["latest"][0]["fallback_reason"], "timeout")

    async def test_csv_export_has_every_row_and_column(self):
        response = await self.client.get("/admin/routing-stats?format=csv", headers=self.admin)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/csv"))
        self.assertIn("attachment", response.headers["content-disposition"])
        rows = list(csv.DictReader(io.StringIO(response.text)))
        self.assertEqual(tuple(rows[0]), CSV_COLUMNS)
        self.assertEqual([r["scenario_id"] for r in rows], ["production-a", "production-b", ""])
        self.assertEqual(rows[0]["zone_ids"], "1 2")
        self.assertEqual(rows[2]["distance_m"], "")

    async def test_only_admin_and_valid_format(self):
        self.assertEqual((await self.client.get("/admin/routing-stats")).status_code, 401)
        self.assertEqual((await self.client.get("/admin/routing-stats", headers=self.recycler)).status_code, 403)
        bad = await self.client.get("/admin/routing-stats?format=xlsx", headers=self.admin)
        self.assertEqual(bad.status_code, 422)


class GenerateZonesRecordsRunsTests(unittest.IsolatedAsyncioTestCase):
    async def run_endpoint(self, flag):
        from fastapi import BackgroundTasks
        from models import RequestStatus
        from routers import clustering

        pending = [request(i, 47.11 + i / 500, 51.88 + i / 400) for i in range(1, 7)]
        for r in pending:
            r.status = RequestStatus.PENDING
        added = []
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: pending))
        db = SimpleNamespace(execute=AsyncMock(return_value=result), add=added.append,
                             flush=AsyncMock(), commit=AsyncMock())
        with patch.object(settings, "ROUTING_MODEL", flag):
            await clustering.generate_zones(BackgroundTasks(), None, db, None)
        return [row for row in added if isinstance(row, RoutingRun)]

    async def test_model_runs_are_recorded_in_the_same_transaction(self):
        runs = await self.run_endpoint("qosyu_p")
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].outcome, "model")
        self.assertEqual(runs[0].n_requests, 6)

    async def test_dbscan_flag_records_nothing(self):
        self.assertEqual(await self.run_endpoint("dbscan"), [])


@functools.lru_cache(maxsize=None)
def live_results():
    return {name: routing_demo.compute(name) for name in routing_demo.SCENARIOS}


class DemoComputeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = live_results()

    def test_each_method_visits_every_request_once_within_capacity(self):
        for name, data in self.results.items():
            ids = sorted(r["id"] for r in data["requests"])
            self.assertEqual(len(ids), int(name.split("-")[1]))
            for method in ("P", "B1", "B0"):
                trips = data["methods"][method]["trips"]
                self.assertEqual(sorted(i for trip in trips for i in trip["stops"]), ids, (name, method))
                self.assertTrue(all(trip["load_kg"] <= 400 for trip in trips))
                self.assertEqual(sum(t["distance_m"] for t in trips), data["methods"][method]["distance_m"])
                self.assertEqual(sum(t["duration_s"] for t in trips), data["methods"][method]["duration_s"])
            self.assertEqual(len(data["methods"]["B0"]["trips"]), len(ids))
            self.assertTrue(data["methods"]["B0"]["counterfactual"])

    def test_comparison_is_p_against_b1_and_b0_only_and_consistent(self):
        for data in self.results.values():
            self.assertEqual(set(data["methods"]), {"P", "B1", "B0"})
            self.assertEqual(set(data["comparison"]), {"vs_B1", "vs_B0"})
            for key, baseline in (("vs_B1", "B1"), ("vs_B0", "B0")):
                distance = data["comparison"][key]["distance_m"]
                self.assertEqual(distance["model"], data["methods"]["P"]["distance_m"])
                self.assertEqual(distance["baseline"], data["methods"][baseline]["distance_m"])
                self.assertEqual(distance["saved"], distance["baseline"] - distance["model"])
            self.assertGreater(data["comparison"]["vs_B0"]["distance_m"]["saved"], 0)

    def test_control_c_and_notes_are_in_methodology(self):
        for data in self.results.values():
            method = data["methodology"]
            self.assertEqual(method["control"]["method"], "C")
            p, c = data["methods"]["P"]["distance_m"], method["control"]["distance_m"]
            self.assertEqual(method["control"]["p_minus_c_distance_pct"], round(100 * (p - c) / c, 1))
            self.assertIn("статистически незначима", method["notes"]["control"])
            self.assertIn("контрфактический", method["notes"]["b0"])
            self.assertEqual(method["epsilon"], "1/10")
            self.assertEqual(method["vendor_manifest_sha256"], vendor.manifest_digest())
            self.assertEqual(method["geometry"], "SCHEMATIC_STRAIGHT_SEGMENTS")

    def test_scenarios_are_fictional_and_inside_atyrau(self):
        for data in self.results.values():
            for r in data["requests"]:
                self.assertTrue(47.05 < r["lat"] < 47.17 and 51.80 < r["lon"] < 52.00)
                self.assertEqual(set(r), {"id", "lat", "lon", "weight_kg", "pickup_from", "pickup_to"})


class DemoEndpointTests(unittest.IsolatedAsyncioTestCase):
    """Live path: used only when the precomputed file does not match the model."""

    async def asyncSetUp(self):
        rate_limiter._local.clear()
        routing_demo._cache.clear()
        self.no_file = patch.dict(routing_demo.PRECOMPUTED, clear=True)
        self.no_file.start()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")

    async def asyncTearDown(self):
        await self.client.aclose()
        self.no_file.stop()
        routing_demo._cache.clear()

    async def test_cached_in_memory_and_computed_once_for_concurrent_calls(self):
        fake = {"scenario": {"id": "atyrau-12"}}
        with patch.object(routing_demo, "compute", return_value=fake) as compute:
            responses = await asyncio.gather(*[
                self.client.post("/public/routing-demo", json={"scenario": "atyrau-12"}) for _ in range(3)])
            again = await self.client.post("/public/routing-demo", json={"scenario": "atyrau-12"})
        self.assertTrue(all(r.status_code == 200 for r in responses))
        self.assertEqual(compute.call_count, 1)
        self.assertTrue(again.json()["cached"])

    async def test_unknown_scenario_and_extra_fields_are_rejected(self):
        for body in ({"scenario": "almaty-99"}, {"scenario": "atyrau-12", "points": []}):
            self.assertEqual((await self.client.post("/public/routing-demo", json=body)).status_code, 422)

    async def test_rate_limited_per_ip(self):
        with patch.object(routing_demo, "compute", return_value={"scenario": {}}):
            codes = [(await self.client.post("/public/routing-demo", json={})).status_code for _ in range(31)]
        self.assertEqual(codes[:30], [200] * 30)
        self.assertEqual(codes[30], 429)

    async def test_busy_model_is_a_503_not_a_crash(self):
        with patch.object(routing_demo, "compute", side_effect=rm.ModelUnavailable("busy")):
            response = await self.client.post("/public/routing-demo", json={"scenario": "atyrau-25"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["retry-after"], "60")
        self.assertNotIn("atyrau-25", routing_demo._cache)


class PrecomputedDemoTests(unittest.TestCase):
    """The shipped file from scripts/precompute_demo.py is what production serves."""

    @classmethod
    def setUpClass(cls):
        cls.payload = json.loads(routing_demo.CACHE_PATH.read_text(encoding="utf-8"))

    def test_shipped_file_matches_the_vendored_model_and_both_scenarios(self):
        self.assertEqual(self.payload["vendor_manifest_sha256"], vendor.manifest_digest())
        self.assertEqual(set(routing_demo.load_precomputed()), set(routing_demo.SCENARIOS))
        self.assertEqual(set(routing_demo.PRECOMPUTED), set(routing_demo.SCENARIOS))

    def test_plans_equal_a_live_run_of_the_current_model(self):
        """Same trips, distances, times and comparison as P, B1, B0 and C give today."""
        def plan(data):
            methods = {name: None if m is None else {
                **{k: m[k] for k in ("method", "status", "termination", "distance_m", "duration_s",
                                     "counterfactual")},
                "trips": [{k: v for k, v in trip.items() if k != "path"} for trip in m["trips"]]}
                for name, m in data["methods"].items()}
            methodology = {k: v for k, v in data["methodology"].items()
                           if k not in ("geometry", "geometry_source", "notes")}
            notes = {k: v for k, v in data["methodology"]["notes"].items() if k != "distances"}
            return (data["scenario"], data["requests"], methods, data["comparison"], methodology, notes)

        for name, live in live_results().items():
            self.assertEqual(plan(self.payload["scenarios"][name]), plan(live), name)

    def test_every_trip_has_a_drawn_path_through_its_stops_in_order(self):
        for name, data in self.payload["scenarios"].items():
            depot = [data["scenario"]["depot"]["lat"], data["scenario"]["depot"]["lon"]]
            point = {r["id"]: [r["lat"], r["lon"]] for r in data["requests"]}
            legs = 0
            for method in ("P", "B1", "B0"):
                for trip in data["methods"][method]["trips"]:
                    path = trip["path"]
                    self.assertEqual((path[0], path[-1]), (depot, depot), (name, method))
                    position = 0
                    for stop in trip["stops"]:  # each stop is on the path, in trip order
                        position = path.index(point[stop], position + 1)
                    legs += len(trip["stops"]) + 1
            source = data["methodology"]["geometry_source"]
            self.assertEqual(source["legs_road"] + source["legs_straight"], source["legs_total"])
            self.assertEqual(source["legs_total"], legs)
            self.assertTrue(source["drawing_only"])
            self.assertEqual(data["methodology"]["geometry"], "PRECOMPUTED_ROAD_GEOMETRY")
            self.assertIn("предрасчитанная заранее", data["methodology"]["notes"]["distances"])
            self.assertIn("матрице модели", data["methodology"]["notes"]["distances"])
            self.assertIn("статистически незначима", data["methodology"]["notes"]["control"])

    def test_stale_or_foreign_file_is_ignored(self):
        def written(payload):
            handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
            with handle:
                json.dump(payload, handle)
            self.addCleanup(Path(handle.name).unlink)
            return Path(handle.name)

        moved = json.loads(json.dumps(self.payload))
        moved["scenarios"]["atyrau-12"]["requests"][0]["lat"] += 0.01
        self.assertEqual(set(routing_demo.load_precomputed(written(moved))), {"atyrau-25"})
        with self.assertLogs("qosyu.routing_demo", "WARNING"):
            for change in ({"vendor_manifest_sha256": "0" * 64}, {"detour_factor": 1.5}, {"format": 99}):
                self.assertEqual(routing_demo.load_precomputed(written({**self.payload, **change})), {})
            self.assertEqual(routing_demo.load_precomputed(Path("/nonexistent/demo.json")), {})


class PrecomputedDemoEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        rate_limiter._local.clear()
        routing_demo._cache.clear()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_served_from_the_file_without_running_the_model(self):
        with patch.object(routing_demo, "compute", side_effect=AssertionError("model must not run")), \
                patch.object(rm, "run_methods", side_effect=AssertionError("model must not run")):
            for name in routing_demo.SCENARIOS:
                response = await self.client.post("/public/routing-demo", json={"scenario": name})
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertTrue(body["cached"])
                self.assertEqual(set(body), {"scenario", "requests", "methods", "comparison", "methodology",
                                             "computed_at", "cached"})
                self.assertEqual(set(body["methods"]), {"P", "B1", "B0"})
                self.assertEqual(body["methodology"]["control"]["method"], "C")
                self.assertEqual(body["scenario"]["id"], name)
        self.assertEqual(routing_demo._cache, {})

    async def test_default_scenario_and_validation_still_apply(self):
        response = await self.client.post("/public/routing-demo")
        self.assertEqual(response.json()["scenario"]["id"], "atyrau-12")
        self.assertEqual((await self.client.post("/public/routing-demo", json={"scenario": "x"})).status_code, 422)


class LandingDemoMarkupTests(unittest.TestCase):
    def test_landing_has_the_demo_block_without_login(self):
        from public_pages import frontend

        page = frontend("ru")
        self.assertIn('id="model"', page)
        self.assertIn('data-action="model-demo"', page)
        self.assertIn('id="modelDemoMap"', page)
        self.assertIn("/static/js/routing-demo.js", page)
        self.assertIn('class="model-demo-method"', page)  # «О методике» is collapsible


if __name__ == "__main__":
    unittest.main()
