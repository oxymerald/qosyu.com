"""Run only against an isolated test database; modifies test users and requests."""
import asyncio
import os
import unittest
import uuid

import httpx


async def approve(email, **values):
    """Stands in for the administrator's approval in the isolated database."""
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import create_async_engine

    from config import settings
    from models import User

    engine = create_async_engine(settings.DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(update(User).where(User.email == email).values(is_approved=True, **values))
    await engine.dispose()


@unittest.skipUnless(os.getenv("QOSYU_ISOLATED_TEST") == "1", "requires isolated test instance")
class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_pickup_lifecycle_permissions_and_concurrent_zones(self):
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=30) as client:
            suffix = uuid.uuid4().hex[:10]
            headers = []
            for role, name in [("sme", "Shop"), ("recycler", "Recycler A"), ("recycler", "Recycler B")]:
                email = f"{role}-{len(headers)}-{suffix}@example.com"
                password = "LocalTest-2026!"
                response = await client.post("/auth/register", json={"email": email, "password": password, "company_name": name, "role": role, "consent": True})
                self.assertEqual(response.status_code, 201, response.text)
                if role == "recycler":
                    await approve(email)
                response = await client.post("/auth/login", json={"email": email, "password": password})
                self.assertEqual(response.status_code, 200, response.text)
                headers.append({"Authorization": f"Bearer {response.json()['access_token']}"})
            sme, recycler, other = headers
            self.assertEqual((await client.post("/requests/create", headers=recycler, json={"waste_type": "plastic", "weight_kg": 5, "latitude": 47.1, "longitude": 51.88})).status_code, 403)
            ids = []
            for lat, lon in [(47.1167, 51.88), (47.1167, 51.904), (47.3, 52.1)]:
                r = await client.post("/requests/create", headers=sme, json={"waste_type": "cardboard", "weight_kg": 10, "latitude": lat, "longitude": lon, "address": "  Test street 1  ", "pickup_note": "Courtyard entrance <test>"})
                self.assertEqual(r.status_code, 201, r.text)
                self.assertEqual(r.json()["address"], "Test street 1")
                ids.append(r.json()["id"])
            saved = (await client.get("/requests/my", headers=sme)).json()
            self.assertTrue(all(r["pickup_note"] == "Courtyard entrance <test>" for r in saved))
            self.assertEqual(len((await client.get("/requests/my", headers=sme)).json()), 3)
            self.assertEqual((await client.get("/requests/my", headers=other)).json(), [])
            extra = await client.post("/requests/create", headers=sme, json={"waste_type": "plastic", "weight_kg": 4, "latitude": 47.1167, "longitude": 51.892})
            self.assertEqual(extra.status_code, 201, extra.text)
            extra_id = extra.json()["id"]
            # Two workers may run together, but a request must never appear in two zones.
            a, b = await asyncio.gather(*[client.post("/clustering/generate-zones", headers=h) for h in [recycler, other]])
            self.assertIn(200, [a.status_code, b.status_code])
            self.assertTrue(all(r.status_code in [200, 409] for r in [a, b]), [a.text, b.text])
            zone_ids = [z for r in [a, b] if r.status_code == 200 for z in r.json()["zone_ids"]]
            seen = []
            selected_zone = None
            for zid in zone_ids:
                response = await client.get(f"/recycler/zones/{zid}/route", headers=recycler)
                self.assertEqual(response.status_code, 200, response.text)
                route = response.json()
                self.assertTrue(route["approximate"])
                self.assertEqual(route["source"], "heuristic")
                relevant = [s["request_id"] for s in route["stops"] if s["request_id"] in ids]
                for stop in route["stops"]:
                    if stop["request_id"] in ids:
                        self.assertEqual(stop["address"], "Test street 1")
                        self.assertEqual(stop["pickup_note"], "Courtyard entrance <test>")
                seen.extend(relevant)
                if ids[0] in relevant:
                    selected_zone = zid
                    self.assertIn(ids[1], relevant)
            self.assertEqual(sorted(seen), sorted(ids))
            self.assertIsNotNone(selected_zone)
            url = f"/recycler/zones/{selected_zone}"
            self.assertEqual((await client.get(url + "/route?start_lat=47.12", headers=recycler)).status_code, 422)
            r = await client.get(url + "/route?start_lat=47.12&start_lon=51.9", headers=recycler)
            self.assertEqual(r.json()["start"], {"lat": 47.12, "lon": 51.9})
            self.assertEqual((await client.get(url + "/route", headers=sme)).status_code, 403)
            # A business may still cancel while the zone is open; the zone shrinks consistently.
            before = (await client.get(url + "/route", headers=recycler)).json()
            self.assertIn(extra_id, [s["request_id"] for s in before["stops"]])
            self.assertEqual((await client.delete(f"/requests/{extra_id}", headers=sme)).status_code, 200)
            after = await client.get(url + "/route", headers=recycler)
            self.assertEqual(after.status_code, 200, after.text)
            self.assertNotIn(extra_id, [s["request_id"] for s in after.json()["stops"]])
            self.assertEqual(after.json()["total_weight_kg"], before["total_weight_kg"] - 4)
            a, b = await asyncio.gather(client.post(url + "/assign", headers=recycler), client.post(url + "/assign", headers=other))
            self.assertEqual(sorted([a.status_code, b.status_code]), [200, 409])
            winner, loser = (recycler, other) if a.status_code == 200 else (other, recycler)
            self.assertEqual((await client.delete(f"/requests/{ids[0]}", headers=sme)).status_code, 409)
            # Releasing returns the zone to everyone; only the holder may release it.
            self.assertEqual((await client.post(url + "/release", headers=loser)).status_code, 404)
            self.assertEqual((await client.post(url + "/release", headers=winner)).status_code, 200)
            reqs = (await client.get("/requests/my", headers=sme)).json()
            self.assertEqual({r["status"] for r in reqs if r["id"] in ids[:2]}, {"clustered"})
            self.assertEqual((await client.post(url + "/assign", headers=winner)).status_code, 200)
            self.assertEqual((await client.get(url + "/route", headers=loser)).status_code, 403)
            self.assertEqual((await client.post(url + "/complete", headers=loser)).status_code, 404)
            mine = (await client.get("/recycler/zones/my", headers=winner)).json()
            self.assertIn(selected_zone, [z["id"] for z in mine])
            foreign = await client.post(url + "/complete", headers=winner, json={"weights": {"999999999": 5}})
            self.assertEqual(foreign.status_code, 422, foreign.text)
            done = await client.post(url + "/complete", headers=winner, json={"weights": {str(ids[0]): 12.5}})
            self.assertEqual(done.status_code, 200, done.text)
            self.assertEqual((await client.post(url + "/complete", headers=winner)).status_code, 409)
            mine = (await client.get("/recycler/zones/my", headers=winner)).json()
            self.assertNotIn(selected_zone, [z["id"] for z in mine])
            reqs = (await client.get("/requests/my", headers=sme)).json()
            self.assertEqual({r["status"] for r in reqs if r["id"] in ids[:2]}, {"collected"})
            first = next(r for r in reqs if r["id"] == ids[0])
            self.assertEqual(first["actual_weight_kg"], 12.5)
            self.assertTrue(first["assigned_at"] and first["collected_at"], first)
            # The business confirms the pickup; weighed mass replaces the declared one in ESG.
            self.assertEqual((await client.post(f"/requests/{ids[0]}/confirm", headers=winner)).status_code, 403)
            self.assertEqual((await client.post(f"/requests/{ids[0]}/confirm", headers=sme)).status_code, 200)
            self.assertEqual((await client.post(f"/requests/{ids[0]}/confirm", headers=sme)).status_code, 409)
            self.assertEqual((await client.get("/analytics/esg/sme", headers=sme)).json()["total_recycled_kg"], 22.5)
            confirmed = next(r for r in (await client.get("/requests/my", headers=sme)).json() if r["id"] == ids[0])
            self.assertIsNotNone(confirmed["verified_at"])
            # Pilot metrics for the operator: JSON summary and per-request CSV.
            admin_email = f"admin-{suffix}@example.com"
            await client.post("/auth/register", json={"email": admin_email, "password": "LocalTest-2026!", "company_name": "Ops", "role": "sme", "consent": True})
            from models import UserRole
            await approve(admin_email, role=UserRole.ADMIN)
            login = await client.post("/auth/login", json={"email": admin_email, "password": "LocalTest-2026!"})
            admin = {"Authorization": f"Bearer {login.json()['access_token']}"}
            self.assertEqual((await client.get("/admin/pilot-metrics", headers=sme)).status_code, 403)
            metrics = await client.get("/admin/pilot-metrics?days=7", headers=admin)
            self.assertEqual(metrics.status_code, 200, metrics.text)
            m = metrics.json()
            self.assertGreaterEqual(m["requests"]["verified"], 1)
            self.assertGreaterEqual(m["trips"]["count"], 1)
            self.assertGreaterEqual(m["wait_hours"]["to_pickup"]["n"], 2)
            csv_text = (await client.get("/admin/pilot-metrics?days=7&format=csv", headers=admin)).text
            self.assertIn(f"\n{ids[0]},", csv_text)
            self.assertEqual((await client.get("/ai/status")).json()["available"], False)


if __name__ == "__main__":
    unittest.main()
