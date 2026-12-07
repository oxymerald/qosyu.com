"""Operator alerts in Telegram: mocked transport only, never the real API."""
import asyncio
import functools
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import BackgroundTasks
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from config import settings
from database import get_db
from main import app
from models import PilotApplication, WasteType
from schemas import WasteRequestCreate
from security import rate_limiter
from services import telegram_notify

TOKEN = "123456:secret-test-token"
CHAT = "-1001234567890"


def configured(token=TOKEN, chat=CHAT):
    return patch.multiple(settings, TELEGRAM_BOT_TOKEN=token, TELEGRAM_CHAT_ID=chat)


class SendAlertTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        telegram_notify._warned_unconfigured = False
        self.calls = []

    def transport(self, status=200, body=None, error=None):
        def handler(request):
            self.calls.append(request)
            if error:
                raise error("boom", request=request)
            return httpx.Response(status, json=body or {"ok": status == 200})
        return httpx.MockTransport(handler)

    async def test_sends_plain_text_to_the_operator_chat(self):
        with configured():
            ok = await telegram_notify.send_alert("hello", transport=self.transport())
        self.assertTrue(ok)
        self.assertEqual(len(self.calls), 1)
        request = self.calls[0]
        self.assertEqual(str(request.url), f"https://api.telegram.org/bot{TOKEN}/sendMessage")
        payload = json.loads(request.content)
        self.assertEqual(payload["chat_id"], CHAT)
        self.assertEqual(payload["text"], "hello")
        self.assertNotIn("parse_mode", payload)

    async def test_missing_token_or_chat_is_a_warning_and_no_request(self):
        for token, chat in (("", CHAT), (TOKEN, ""), ("  ", "  ")):
            telegram_notify._warned_unconfigured = False
            with configured(token, chat), self.assertLogs("qosyu.telegram_notify", "WARNING") as logs:
                self.assertFalse(await telegram_notify.send_alert("x", transport=self.transport()))
            self.assertIn("not set", logs.output[0])
        self.assertEqual(self.calls, [])

    async def test_telegram_error_is_logged_without_the_token(self):
        transport = self.transport(400, {"ok": False, "description": "Bad Request: chat not found"})
        with configured(), self.assertLogs("qosyu.telegram_notify", "WARNING") as logs:
            self.assertFalse(await telegram_notify.send_alert("x", transport=transport))
        self.assertIn("chat not found", logs.output[0])
        self.assertNotIn(TOKEN, "".join(logs.output))

    async def test_network_errors_and_timeouts_never_raise(self):
        for error in (httpx.ReadTimeout, httpx.ConnectError):
            with configured(), self.assertLogs("qosyu.telegram_notify", "WARNING") as logs:
                self.assertFalse(await telegram_notify.send_alert("x", transport=self.transport(error=error)))
            self.assertIn(error.__name__, logs.output[0])
            self.assertNotIn(TOKEN, "".join(logs.output))

    async def test_a_hanging_api_is_cut_off_by_the_hard_timeout(self):
        async def hang(request):
            await asyncio.sleep(30)

        started = time.monotonic()
        with configured(), patch.object(telegram_notify, "TIMEOUT_S", 0.05), \
                self.assertLogs("qosyu.telegram_notify", "WARNING") as logs:
            self.assertFalse(await telegram_notify.send_alert("x", transport=httpx.MockTransport(hang)))
        self.assertLess(time.monotonic() - started, 2)
        self.assertIn("timeout", logs.output[0])

    def test_default_timeout_is_three_to_four_seconds(self):
        self.assertTrue(3 <= telegram_notify.TIMEOUT_S <= 4)

    def test_messages_are_short_and_carry_no_contacts(self):
        pilot = SimpleNamespace(id=7, company_name="Cafe  Nur\n", contact="+7 700 000 00 00",
                                comment="secret", language="kk")
        message = telegram_notify.pilot_text(pilot)
        self.assertIn("#7", message)
        self.assertIn("Cafe Nur", message)
        self.assertNotIn("+7 700", message)
        self.assertNotIn("secret", message)
        request = SimpleNamespace(id=42, waste_type=WasteType.CARDBOARD, weight_kg=12.5)
        message = telegram_notify.request_text(request, "x" * 500)
        self.assertIn("#42", message)
        self.assertIn("cardboard, 12.5 кг", message)
        self.assertLess(len(message), 200)


class PilotAlertEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        async with self.engine.begin() as connection:
            await connection.execute(text(f"ATTACH DATABASE ':memory:' AS {settings.DATABASE_SCHEMA}"))
            await connection.run_sync(PilotApplication.__table__.create)

        async def isolated_db():
            async with AsyncSession(self.engine) as db:
                yield db

        app.dependency_overrides[get_db] = isolated_db
        rate_limiter._local.clear()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
        self.payload = {"company_name": "Test cafe", "contact": "test@example.com", "comment": "hi", "consent": True}

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()

    async def test_new_pilot_application_schedules_one_alert(self):
        with patch.object(telegram_notify, "send_alert", AsyncMock(return_value=True)) as send:
            response = await self.client.post("/public/pilot", json=self.payload)
        self.assertEqual(response.status_code, 201)
        send.assert_awaited_once()
        message = send.await_args.args[0]
        self.assertIn("Test cafe", message)
        self.assertNotIn("test@example.com", message)

    async def test_failing_telegram_never_breaks_the_application(self):
        def down(request):
            raise httpx.ConnectTimeout("down", request=request)

        failing = functools.partial(telegram_notify.send_alert, transport=httpx.MockTransport(down))
        with configured(), patch.object(telegram_notify, "send_alert", failing), \
                self.assertLogs("qosyu.telegram_notify", "WARNING"):
            response = await self.client.post("/public/pilot", json=self.payload)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {"accepted": True})
        async with AsyncSession(self.engine) as db:
            self.assertEqual((await db.execute(select(PilotApplication))).scalar_one().company_name, "Test cafe")


class BusinessRequestAlertTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_business_request_schedules_one_alert_after_commit(self):
        from routers import requests as requests_router

        order = []

        async def refresh(obj):
            obj.id = 99

        db = SimpleNamespace(add=lambda obj: order.append("add"), commit=AsyncMock(side_effect=lambda: order.append("commit")),
                             refresh=AsyncMock(side_effect=refresh))
        user = SimpleNamespace(id=5, company_name="Magnum Atyrau")
        data = WasteRequestCreate(waste_type="plastic", weight_kg=30, latitude=47.11, longitude=51.9)
        tasks = BackgroundTasks()
        created = await requests_router.create_request(data, tasks, db, user)
        self.assertEqual(created.id, 99)
        self.assertEqual(order, ["add", "commit"])
        self.assertEqual(len(tasks.tasks), 1)
        task = tasks.tasks[0]
        self.assertIs(task.func, telegram_notify.send_alert)
        self.assertIn("#99", task.args[0])
        self.assertIn("Magnum Atyrau", task.args[0])
        self.assertIn("plastic, 30 кг", task.args[0])
