"""Pilot metrics, the bot's admin menu and the new-recycler alert."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config import settings
from models import RequestStatus, User, UserRole, WasteType
from services import pilot_metrics

T0 = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)


def request(rid, sme, status, kg, actual=None, assigned_h=None, collected_h=None):
    at = lambda h: None if h is None else T0 + timedelta(hours=h)  # noqa: E731
    return NS(id=rid, sme_id=sme, status=status, weight_kg=kg, actual_weight_kg=actual,
              waste_type=WasteType.CARDBOARD, created_at=T0, clustered_at=None,
              assigned_at=at(assigned_h), collected_at=at(collected_h), verified_at=None)


class SummaryTests(unittest.TestCase):
    def test_trip_wait_repeat_and_model_figures(self):
        a = request(1, 10, RequestStatus.VERIFIED, 20, actual=25, assigned_h=2, collected_h=4)
        b = request(2, 10, RequestStatus.COLLECTED, 15, assigned_h=2, collected_h=6)
        c = request(3, 11, RequestStatus.PENDING, 5)
        zone = NS(id=7, optimized_route={"source": "qosyu_p", "distance_meters": 8000})
        runs = [NS(outcome="model", distance_m=8000, b1_distance_m=10000, b0_distance_m=16000),
                NS(outcome="fallback", distance_m=None, b1_distance_m=None, b0_distance_m=None)]
        m = pilot_metrics.summarize([a, b, c], [(zone, [a, b])], runs, 30)
        self.assertEqual(m["requests"], {"created": 3, "collected": 2, "verified": 1,
                                         "confirmation_rate_pct": 50.0, "weighed_share_pct": 50.0})
        self.assertEqual(m["kg_collected"], 40.0)  # weighed 25 + declared 15
        self.assertEqual(m["trips"]["count"], 1)
        self.assertEqual(m["trips"]["km_mean"], 8.0)
        self.assertEqual(m["trips"]["kg_per_km"], 5.0)
        self.assertEqual(m["wait_hours"]["to_pickup"], {"n": 2, "median": 5.0, "mean": 5.0})
        self.assertEqual(m["businesses"], {"active": 2, "repeat": 1, "repeat_rate_pct": 50.0})
        self.assertEqual(m["routing"]["saved_vs_b1_pct"], 20.0)
        self.assertEqual(m["routing"]["saved_vs_b0_pct"], 50.0)
        self.assertEqual(m["routing"]["fallback_runs"], 1)
        self.assertIn("P короче B1 на 20.0%", pilot_metrics.telegram_text(m))
        rows = pilot_metrics.to_csv([a, b, c], [(zone, [a, b])]).splitlines()
        self.assertEqual(rows[0].split(",")[0], "request_id")
        self.assertIn(",7,qosyu_p,", rows[1])
        self.assertTrue(rows[1].endswith(",2.0,4.0"))

    def test_empty_period_has_no_division_errors(self):
        m = pilot_metrics.summarize([], [], [], 30)
        self.assertIsNone(m["requests"]["confirmation_rate_pct"])
        self.assertIsNone(m["trips"]["kg_per_km"])
        self.assertIn("—", pilot_metrics.telegram_text(m))


class DbTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        async with self.engine.begin() as conn:
            await conn.execute(text(f"ATTACH DATABASE ':memory:' AS {settings.DATABASE_SCHEMA}"))
            await conn.run_sync(User.__table__.create)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.sessions() as db:
            self.admin = User(email="admin@example.com", hashed_password="x", company_name="Admin",
                              role=UserRole.ADMIN, telegram_chat_id=500)
            self.sme = User(email="sme@example.com", hashed_password="x", company_name="Cafe",
                            role=UserRole.SME, telegram_chat_id=600)
            self.rec = User(email="rec@example.com", hashed_password="x", company_name="Eco", role=UserRole.RECYCLER)
            db.add_all([self.admin, self.sme, self.rec])
            await db.commit()

    async def asyncTearDown(self):
        await self.engine.dispose()


class BotAdminTests(DbTestCase):
    def update(self, chat_id, data):
        query = NS(data=data, answer=AsyncMock(), edit_message_text=AsyncMock())
        return NS(effective_chat=NS(id=chat_id), callback_query=query), query

    async def test_only_an_admin_chat_can_approve_or_block(self):
        from routers import telegram_bot

        with patch.object(telegram_bot, "async_session_maker", self.sessions):
            update, query = self.update(600, f"adm:ok:{self.rec.id}")
            await telegram_bot.admin_callback(update, None)
            query.edit_message_text.assert_awaited_once_with("Недостаточно прав.")
            async with self.sessions() as db:
                self.assertFalse((await db.get(User, self.rec.id)).is_approved)

            update, query = self.update(500, "adm:pending")
            await telegram_bot.admin_callback(update, None)
            self.assertIn(f"#{self.rec.id} · Eco", query.edit_message_text.await_args.args[0])

            update, query = self.update(500, f"adm:ok:{self.rec.id}")
            await telegram_bot.admin_callback(update, None)
            self.assertIn("✅ Одобрен", query.edit_message_text.await_args.args[0])
            async with self.sessions() as db:
                self.assertTrue((await db.get(User, self.rec.id)).is_approved)

            update, query = self.update(500, f"adm:block:{self.sme.id}")  # not a recycler
            await telegram_bot.admin_callback(update, None)
            async with self.sessions() as db:
                self.assertTrue((await db.get(User, self.sme.id)).is_active)


class NewRecyclerAlertTests(DbTestCase):
    async def test_admin_chats_get_buttons(self):
        from services import telegram_notify

        sent = []

        def handler(req):
            sent.append(json.loads(req.content))
            return httpx.Response(200, json={"ok": True})

        with patch.object(settings, "TELEGRAM_BOT_TOKEN", "123:test-token-value"), \
                patch("database.async_session_maker", self.sessions):
            await telegram_notify.new_recycler_alert(self.rec.id, "Eco", transport=httpx.MockTransport(handler))
        self.assertEqual([m["chat_id"] for m in sent], [500])
        buttons = sent[0]["reply_markup"]["inline_keyboard"][0]
        self.assertEqual([b["callback_data"] for b in buttons], [f"adm:ok:{self.rec.id}", f"adm:block:{self.rec.id}"])

    async def test_registering_a_recycler_schedules_the_alert(self):
        from database import get_db
        from main import app
        from security import rate_limiter
        from services import telegram_notify

        async def isolated_db():
            async with self.sessions() as db:
                yield db

        app.dependency_overrides[get_db] = isolated_db
        rate_limiter._local.clear()
        try:
            with patch.object(telegram_notify, "new_recycler_alert", AsyncMock()) as alert:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
                    for email, role in (("s2@example.com", "sme"), ("r2@example.com", "recycler")):
                        response = await client.post("/auth/register", json={
                            "email": email, "password": "Password1", "company_name": "New", "role": role,
                            "consent": True})
                        self.assertEqual(response.status_code, 201, response.text)
            alert.assert_awaited_once_with(response.json()["id"], "New")
        finally:
            app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
