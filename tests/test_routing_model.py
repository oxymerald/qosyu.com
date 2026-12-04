"""Production adapter for routing model P: mapping, limits and DBSCAN fallback.

No database, network or 2GIS quota is used."""
import asyncio
import random
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import vendor
from config import settings
from schemas import GenerateZonesIn, WasteRequestCreate
from services import geo, routing_model as rm

DEPOT = (47.1167, 51.8833)


def request(i, lat, lon, kg=30.0, window=(None, None)):
    return SimpleNamespace(id=i, latitude=lat, longitude=lon, weight_kg=kg,
                           pickup_from_min=window[0], pickup_to_min=window[1])


def city(n, seed=1, kg=(10, 60), spread=(0.02, 0.03)):
    rng = random.Random(seed)
    return [request(i, DEPOT[0] + rng.uniform(-spread[0], spread[0]), DEPOT[1] + rng.uniform(-spread[1], spread[1]),
                    kg=float(rng.randint(*kg))) for i in range(1, n + 1)]


def plan(requests, fleet=None):
    return asyncio.run(rm.plan_zones(requests, fleet or rm.Fleet(capacity_kg=400)))


def covered(plans):
    return sorted(r.id for p in plans for r in p.requests)


class MatrixTests(unittest.TestCase):
    def test_metric_closure_gives_triangle_inequality_and_never_lengthens_arcs(self):
        distance = [[0, 10, 50], [10, 0, 10], [50, 10, 0]]
        duration = [[0, 1, 9], [1, 0, 1], [9, 1, 0]]
        d, t = rm.metric_closure(distance, duration)
        self.assertEqual(d[0][2], 20)
        self.assertEqual(t[0][2], 2)
        for i in range(3):
            for j in range(3):
                self.assertLessEqual(d[i][j], distance[i][j])
                for k in range(3):
                    self.assertLessEqual(d[i][j], d[i][k] + d[k][j])

    def test_road_estimate_uses_detour_factor_and_30_kmh(self):
        points = [DEPOT, (DEPOT[0], DEPOT[1] + 0.024)]
        straight_m = geo.haversine_km(*points) * 1000
        d, t = rm.road_estimate_matrices(points, 1.35)
        self.assertAlmostEqual(d[0][1], straight_m * 1.35, delta=1)
        self.assertEqual(t[0][1], -(-d[0][1] * 3.6 // 30))


class InstanceTests(unittest.TestCase):
    def test_default_and_custom_windows_map_to_the_collection_day(self):
        instance, shadow = rm.build_instance(DEPOT, [request(1, 47.12, 51.89), request(2, 47.11, 51.88, window=(840, 900))],
                                             rm.Fleet(capacity_kg=400))
        first, second = instance.requests
        self.assertEqual((first.ready_time, first.deadline), (3600, 10 * 3600))  # 09:00-18:00 after 08:00
        self.assertEqual((second.ready_time, second.deadline), (6 * 3600, 7 * 3600))  # 14:00-15:00
        self.assertEqual(first.service_time_s, 120 + 6 * 30)
        self.assertEqual(instance.metadata.source, "QOSYU_PRODUCTION")
        self.assertEqual(shadow.requests, instance.requests)

    def test_fleet_size_follows_mass_unless_overridden(self):
        heavy = [request(i, 47.11 + i / 1000, 51.88, kg=150) for i in range(1, 6)]  # 750 kg
        self.assertEqual(len(rm.build_instance(DEPOT, heavy, rm.Fleet(400))[0].vehicles), 3)
        self.assertEqual(len(rm.build_instance(DEPOT, heavy, rm.Fleet(400, vehicles=4))[0].vehicles), 4)
        with self.assertRaises(rm.ModelUnavailable) as error:
            rm.build_instance(DEPOT, heavy, rm.Fleet(400, vehicles=1))
        self.assertEqual(error.exception.reason, "over_capacity")

    def test_window_too_short_for_loading_is_rejected_before_the_model(self):
        huge = [request(1, 47.12, 51.89, kg=900, window=(600, 660))]  # 1 h window, 1.5 h loading
        with self.assertRaises(rm.ModelUnavailable) as error:
            rm.build_instance(DEPOT, huge, rm.Fleet(capacity_kg=1000))
        self.assertEqual(error.exception.reason, "invalid_input")


class PlanTests(unittest.TestCase):
    def test_every_request_once_within_capacity_and_windows(self):
        requests = city(12, seed=3, kg=(40, 120))
        requests[0].pickup_from_min, requests[0].pickup_to_min = 14 * 60, 15 * 60
        plans = plan(requests)
        self.assertEqual(covered(plans), list(range(1, 13)))
        self.assertTrue(all(p.fallback_reason is None for p in plans))
        self.assertGreater(len(plans), 1)  # 12 x 40-120 kg cannot fit one 400 kg vehicle
        for p in plans:
            route = p.route
            self.assertEqual(route["source"], "qosyu_p")
            self.assertEqual(route["request_order"], [r.id for r in p.requests])
            self.assertLessEqual(sum(r.weight_kg for r in p.requests), 400)
            self.assertEqual(route["model"]["epsilon"], "1/10")
            self.assertEqual(route["model"]["vendor_manifest_sha256"], vendor.manifest_digest())
            for r, start in zip(p.requests, route["schedule"]["service_starts"]):
                minutes = int(start[:2]) * 60 + int(start[3:])
                window = (r.pickup_from_min or 540, r.pickup_to_min or 1080)
                self.assertGreaterEqual(minutes, window[0])
                self.assertLessEqual(minutes, window[1])

    def test_large_input_is_split_before_the_model(self):
        requests = city(40, seed=5, kg=(5, 15), spread=(0.01, 0.015))  # one DBSCAN group
        with patch.object(settings, "ROUTING_MAX_STOPS", 15):
            plans = plan(requests)
        self.assertEqual(covered(plans), list(range(1, 41)))
        self.assertTrue(all(p.route["model"]["n_requests"] <= 15 for p in plans if p.route))

    def test_timeout_without_solution_falls_back_to_dbscan_group(self):
        requests = city(8, seed=2)
        with patch.object(settings, "ROUTING_TIMEOUT_S", 1e-9):
            plans = plan(requests)
        self.assertEqual(covered(plans), list(range(1, 9)))
        self.assertTrue(all(p.route is None and p.fallback_reason for p in plans))

    def test_model_error_and_busy_model_fall_back(self):
        requests = city(5, seed=4)
        with patch("qosyu_research.algorithms.insertion.insertion_optimizer", side_effect=RuntimeError("boom")):
            plans = plan(requests)
        self.assertEqual({p.fallback_reason for p in plans}, {"model_error"})
        with patch.object(rm, "_LOCK_WAIT_S", 0.01):
            rm._MODEL_LOCK.acquire()
            try:
                plans = plan(requests)
            finally:
                rm._MODEL_LOCK.release()
        self.assertEqual({p.fallback_reason for p in plans}, {"busy"})
        self.assertEqual(covered(plans), list(range(1, 6)))

    def test_unexpected_adapter_error_still_falls_back(self):
        requests = city(5, seed=11)
        with patch.object(rm, "solve", side_effect=KeyError("bug")), self.assertLogs("qosyu.routing_model"):
            plans = plan(requests)
        self.assertEqual({p.fallback_reason for p in plans}, {"adapter_error"})
        self.assertEqual(covered(plans), list(range(1, 6)))

    def test_request_heavier_than_a_vehicle_gets_its_own_fallback_zone(self):
        requests = city(4, seed=6) + [request(99, 47.12, 51.89, kg=500)]
        plans = plan(requests)
        heavy = [p for p in plans if [r.id for r in p.requests] == [99]]
        self.assertEqual(len(heavy), 1)
        self.assertEqual(heavy[0].fallback_reason, "over_capacity")
        self.assertEqual(covered(plans), [1, 2, 3, 4, 99])

    def test_vendored_model_is_untouched_and_validators_are_restored(self):
        from qosyu_research.validation import direct, evaluator, schema

        plan(city(6, seed=7))
        self.assertIs(evaluator.validate_instance, schema.validate_instance)
        self.assertIs(direct.validate_instance, schema.validate_instance)
        self.assertEqual(vendor.manifest_problems(), [])


class ZoneAndRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_planned_zones_keep_visiting_order_and_model_route(self):
        plans = await rm.plan_zones(city(6, seed=8), rm.Fleet(capacity_kg=400))
        db = SimpleNamespace(add=lambda zone: None, flush=AsyncMock(), commit=AsyncMock())
        zones = await geo.create_planned_zones(db, plans)
        self.assertEqual([z.request_ids for z in zones], [[r.id for r in p.requests] for p in plans])
        self.assertTrue(all(z.optimized_route["source"] == "qosyu_p" for z in zones))
        db.flush.assert_awaited_once()
        db.commit.assert_not_awaited()

    async def test_route_drawing_keeps_the_given_order_without_providers(self):
        stops = [(47.12, 51.89), (47.11, 51.87), (47.13, 51.90)]
        with patch.object(settings, "DGIS_API_KEY", ""):
            route = await geo.compute_route_with_order(DEPOT, stops, [2, 0, 1], "")
        self.assertEqual(route["waypoint_order"], [2, 0, 1])
        self.assertEqual(route["geometry"][1], list(stops[2]))
        self.assertEqual(route["source"], "heuristic")

    async def test_background_recompute_never_overwrites_a_model_route(self):
        zone = SimpleNamespace(id=1, request_ids=[1], optimized_route={"source": "qosyu_p", "request_order": [1]})
        session = AsyncMock()
        session.execute.return_value.scalar_one_or_none = lambda: zone
        context = AsyncMock()
        context.__aenter__.return_value = session
        with patch("database.async_session_maker", new=lambda: context), \
                patch.object(geo, "optimize_route", new=AsyncMock()) as optimize:
            await geo.compute_route_for_zone(1)
        optimize.assert_not_awaited()
        session.commit.assert_not_awaited()


    async def test_generate_zones_endpoint_with_model_flag(self):
        from fastapi import BackgroundTasks
        from models import RequestStatus
        from routers import clustering

        pending = city(9, seed=9)
        for r in pending:
            r.status = RequestStatus.PENDING
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: pending))
        db = SimpleNamespace(execute=AsyncMock(return_value=result), add=lambda zone: None,
                             flush=AsyncMock(), commit=AsyncMock())
        tasks = BackgroundTasks()
        with patch.object(settings, "ROUTING_MODEL", "qosyu_p"):
            response = await clustering.generate_zones(tasks, GenerateZonesIn(capacity_kg=150), db, None)
        self.assertEqual(response["routing_model"], "qosyu_p")
        self.assertEqual(response["fleet"]["capacity_kg"], 150)
        self.assertEqual(response["fallback_zones"], 0)
        self.assertGreaterEqual(response["model_zones"], 2)
        self.assertTrue(all(r.status == RequestStatus.CLUSTERED for r in pending))
        self.assertEqual(tasks.tasks, [])  # no background recompute that would overwrite the order
        db.commit.assert_awaited_once()

    async def test_generate_zones_endpoint_default_flag_is_unchanged_dbscan(self):
        from fastapi import BackgroundTasks
        from models import RequestStatus
        from routers import clustering

        pending = city(4, seed=10)
        for r in pending:
            r.status = RequestStatus.PENDING
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: pending))
        db = SimpleNamespace(execute=AsyncMock(return_value=result), add=lambda zone: None,
                             flush=AsyncMock(), commit=AsyncMock())
        tasks = BackgroundTasks()
        with patch.object(settings, "ROUTING_MODEL", "dbscan"), \
                patch("services.routing_model.plan_zones", new=AsyncMock()) as model:
            response = await clustering.generate_zones(tasks, None, db, None)
        model.assert_not_awaited()
        self.assertEqual(response["routing_model"], "dbscan")
        self.assertEqual(set(response), {"message", "zone_ids", "routing_model"})
        self.assertEqual(len(tasks.tasks), len(response["zone_ids"]))


class SchemaTests(unittest.TestCase):
    def test_fleet_override_is_bounded_and_strict(self):
        self.assertEqual(GenerateZonesIn().vehicles, None)
        for bad in ({"vehicles": 0}, {"vehicles": 11}, {"capacity_kg": 5}, {"extra": 1}):
            with self.assertRaises(ValueError):
                GenerateZonesIn(**bad)

    def test_pickup_window_is_optional_paired_and_inside_the_day(self):
        base = {"waste_type": "cardboard", "weight_kg": 5, "latitude": 47.1, "longitude": 51.9}
        self.assertEqual(WasteRequestCreate(**base).pickup_window_min, (None, None))
        self.assertEqual(WasteRequestCreate(**base, pickup_from="09:30", pickup_to="12:00").pickup_window_min, (570, 720))
        for bad in ({"pickup_from": "09:00"}, {"pickup_from": "07:30", "pickup_to": "12:00"},
                    {"pickup_from": "10:00", "pickup_to": "10:45"}, {"pickup_from": "18:00", "pickup_to": "21:00"}):
            with self.assertRaises(ValueError):
                WasteRequestCreate(**base, **bad)


if __name__ == "__main__":
    unittest.main()
