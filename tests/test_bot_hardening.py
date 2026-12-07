"""Telegram link codes, /link brute-force limit and per-email login limit."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from security import rate_limiter
from services import link_codes


class LinkCodeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        link_codes._local.clear()
        rate_limiter._local.clear()

    async def test_code_is_long_single_use_and_case_insensitive(self):
        with patch.object(rate_limiter, "_redis", None):
            code = await link_codes.issue(42)
            self.assertEqual(len(code), link_codes.CODE_LENGTH)
            self.assertTrue(set(code) <= set(link_codes.ALPHABET))
            self.assertIsNone(await link_codes.redeem("123456"))
            self.assertEqual(await link_codes.redeem(f"  {code.lower()} "), 42)
            self.assertIsNone(await link_codes.redeem(code))

    async def test_link_command_is_rate_limited_per_chat(self):
        from routers import telegram_bot

        replies = []
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=777),
            message=SimpleNamespace(reply_text=AsyncMock(side_effect=lambda text, **_: replies.append(text))),
        )
        context = SimpleNamespace(args=["WRONGCODE2"])
        with patch.object(rate_limiter, "_redis", None):
            for _ in range(telegram_bot.LINK_ATTEMPTS + 1):
                await telegram_bot.link_account(update, context)
        self.assertTrue(all("неверный" in text for text in replies[:-1]), replies)
        self.assertIn("Слишком много попыток", replies[-1])


class LoginEmailLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_production_login_is_limited_per_email_across_ips(self):
        import httpx
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
        from sqlalchemy.pool import StaticPool

        from config import settings
        from database import get_db
        from main import app
        from models import User

        engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        async with engine.begin() as conn:
            await conn.execute(text(f"ATTACH DATABASE ':memory:' AS {settings.DATABASE_SCHEMA}"))
            await conn.run_sync(User.__table__.create)

        async def isolated_db():
            async with AsyncSession(engine, expire_on_commit=False) as db:
                yield db

        app.dependency_overrides[get_db] = isolated_db
        rate_limiter._local.clear()
        codes = []
        try:
            with patch.object(settings, "ENVIRONMENT", "production"), patch.object(rate_limiter, "_redis", None):
                for i in range(11):
                    transport = httpx.ASGITransport(app=app, client=(f"10.0.0.{i}", 1234))
                    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                        response = await client.post(
                            "/auth/login", json={"email": "victim@example.com", "password": "Wrong123"}
                        )
                    codes.append(response.status_code)
        finally:
            app.dependency_overrides.clear()
            rate_limiter._local.clear()
            await engine.dispose()
        self.assertEqual(codes, [401] * 10 + [429])


class ConsentChatAndClientIpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import httpx
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
        from sqlalchemy.pool import StaticPool

        from config import settings
        from database import get_db
        from main import app
        from models import User

        self.engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        async with self.engine.begin() as conn:
            await conn.execute(text(f"ATTACH DATABASE ':memory:' AS {settings.DATABASE_SCHEMA}"))
            await conn.run_sync(User.__table__.create)

        async def isolated_db():
            async with AsyncSession(self.engine, expire_on_commit=False) as db:
                yield db

        self.app = app
        app.dependency_overrides[get_db] = isolated_db
        rate_limiter._local.clear()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
        self.settings = settings

    async def asyncTearDown(self):
        await self.client.aclose()
        self.app.dependency_overrides.clear()
        await self.engine.dispose()

    async def _register(self, email, role="sme", **extra):
        body = {"email": email, "password": "Password1", "company_name": "Cafe", "role": role, **extra}
        return await self.client.post("/auth/register", json=body)

    async def test_registration_requires_and_records_consent(self):
        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import AsyncSession

        from models import User

        self.assertEqual((await self._register("a@example.com")).status_code, 422)
        self.assertEqual((await self._register("a@example.com", consent=False)).status_code, 422)
        self.assertEqual((await self._register("a@example.com", consent=True)).status_code, 201)
        async with AsyncSession(self.engine) as db:
            user = (await db.execute(select(User))).scalar_one()
            self.assertIsNotNone(user.consent_at)

    async def test_blocking_and_password_change_close_the_open_chat(self):
        from auth import create_access_token
        from services.chat_manager import manager

        admin = await self._register("admin@example.com", consent=True)
        user = await self._register("cafe@example.com", consent=True)
        from sqlalchemy import update
        from sqlalchemy.ext.asyncio import AsyncSession

        from models import User, UserRole

        async with AsyncSession(self.engine) as db:
            await db.execute(update(User).where(User.id == admin.json()["id"]).values(role=UserRole.ADMIN))
            await db.commit()
        admin_hdr = {"Authorization": f"Bearer {create_access_token(admin.json()['id'], 'admin')[0]}"}
        user_hdr = {"Authorization": f"Bearer {create_access_token(user.json()['id'], 'sme')[0]}"}
        with patch.object(manager, "close_user", AsyncMock()) as close_user:
            changed = await self.client.post("/auth/change-password", headers=user_hdr,
                                             json={"current_password": "Password1", "new_password": "Password2"})
            self.assertEqual(changed.status_code, 200, changed.text)
            close_user.assert_awaited_once_with(user.json()["id"])
            close_user.reset_mock()
            blocked = await self.client.patch(f"/admin/users/{user.json()['id']}", headers=admin_hdr,
                                              json={"is_active": False})
            self.assertEqual(blocked.status_code, 200, blocked.text)
            close_user.assert_awaited_once_with(user.json()["id"])

    async def test_rate_limit_ip_comes_from_the_trusted_header_only_when_configured(self):
        from starlette.requests import Request

        from security import client_ip

        scope = {"type": "http", "client": ("10.0.0.1", 1), "headers": [
            (b"x-forwarded-for", b"6.6.6.6, 1.2.3.4"), (b"cf-connecting-ip", b"1.2.3.4")]}
        with patch.object(self.settings, "TRUSTED_CLIENT_IP_HEADER", ""):
            self.assertEqual(client_ip(Request(scope)), "10.0.0.1")
        with patch.object(self.settings, "TRUSTED_CLIENT_IP_HEADER", "CF-Connecting-IP"):
            self.assertEqual(client_ip(Request(scope)), "1.2.3.4")
            scope["headers"] = scope["headers"][:1]
            self.assertEqual(client_ip(Request(scope)), "10.0.0.1")


if __name__ == "__main__":
    unittest.main()
