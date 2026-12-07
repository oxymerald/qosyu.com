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


if __name__ == "__main__":
    unittest.main()
