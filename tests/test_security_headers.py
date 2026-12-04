"""Security headers on every response and API docs hidden in production.

The app object is built at import time, so production wiring is checked in a
fresh interpreter; nothing here starts the lifespan or touches a database.
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

import httpx

from config import Settings
from main import app
from security import SecurityHeadersMiddleware

APP_DIR = Path(__file__).resolve().parents[1] / "app"

BASE_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}

PROBE = """
import asyncio, json, httpx
from main import app

async def main():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        result = {}
        for path in ("/docs", "/redoc", "/openapi.json"):
            response = await client.get(path)
            result[path] = response.status_code
        result["hsts"] = (await client.get("/health")).headers.get("strict-transport-security")
        print(json.dumps(result))

asyncio.run(main())
"""


def probe_docs(**env_overrides) -> dict:
    env = {key: value for key, value in os.environ.items()
           if key not in {"ENVIRONMENT", "API_DOCS_ENABLED"}}
    env.update(SECRET_KEY="test-only-secret", TELEGRAM_BOT_TOKEN="", **env_overrides)
    completed = subprocess.run(
        [sys.executable, "-c", PROBE], cwd=APP_DIR, env=env,
        capture_output=True, text=True, timeout=60, check=True,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


class SecurityHeadersTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_base_headers_on_pages_api_static_and_errors(self):
        responses = {
            "/": await self.client.get("/"),
            "/privacy": await self.client.get("/privacy?lang=en"),
            "/health": await self.client.get("/health"),
            "/static/css/app.css": await self.client.get("/static/css/app.css"),
            "api error": await self.client.get("/requests/does-not-exist-anywhere"),
            "html 404": await self.client.get("/no-such-page", headers={"accept": "text/html"}),
        }
        for name, response in responses.items():
            with self.subTest(name):
                for header, value in BASE_HEADERS.items():
                    self.assertEqual(response.headers.get(header), value)
                self.assertEqual(response.headers.get("permissions-policy"), SecurityHeadersMiddleware.PERMISSIONS)
        self.assertEqual(responses["/"].status_code, 200)
        self.assertEqual(responses["html 404"].status_code, 404)

    async def test_permissions_policy_blocks_devices_but_keeps_own_geolocation(self):
        policy = (await self.client.get("/health")).headers["permissions-policy"]
        for feature in ("camera=()", "microphone=()", "payment=()", "usb=()", "geolocation=(self)"):
            self.assertIn(feature, policy)

    async def test_content_policy_does_not_block_map_and_inline_styles(self):
        csp = (await self.client.get("/")).headers["content-security-policy"]
        directives = {part.split()[0]: part.split()[1:] for part in csp.split(";") if part.strip()}
        self.assertIn("https://unpkg.com", directives["script-src"])  # Leaflet
        self.assertIn("https://unpkg.com", directives["style-src"])
        self.assertIn("'unsafe-inline'", directives["style-src"])
        self.assertIn("https://tile.openstreetmap.org", directives["img-src"])
        self.assertIn("'self'", directives["font-src"])  # fonts are served from /static/fonts

    async def test_route_headers_are_not_overwritten(self):
        response = await self.client.get("/robots.txt")
        self.assertEqual(response.headers["cache-control"], "public, max-age=3600")
        self.assertEqual(response.headers["x-frame-options"], "DENY")


class ApiDocsSettingTests(unittest.TestCase):
    def test_docs_follow_environment_unless_set_explicitly(self):
        cases = [
            ("development", None, True),
            ("production", None, False),
            ("Production", None, False),
            ("production", True, True),
            ("development", False, False),
        ]
        for environment, flag, expected in cases:
            with self.subTest(environment=environment, flag=flag):
                config = Settings(_env_file=None, ENVIRONMENT=environment, API_DOCS_ENABLED=flag, SECRET_KEY="x")
                self.assertIs(config.api_docs_enabled, expected)


class ApiDocsWiringTests(unittest.TestCase):
    def test_production_hides_docs_redoc_and_schema(self):
        result = probe_docs(ENVIRONMENT="production")
        self.assertEqual(result["/docs"], 404)
        self.assertEqual(result["/redoc"], 404)
        self.assertEqual(result["/openapi.json"], 404)
        self.assertTrue(result["hsts"])

    def test_explicit_flag_reenables_docs_in_production(self):
        result = probe_docs(ENVIRONMENT="production", API_DOCS_ENABLED="true")
        self.assertEqual(result["/docs"], 200)
        self.assertEqual(result["/openapi.json"], 200)
        self.assertEqual(result["/redoc"], 404)  # ReDoc is never served

    def test_development_serves_docs(self):
        result = probe_docs(ENVIRONMENT="development")
        self.assertEqual(result["/docs"], 200)
        self.assertEqual(result["/openapi.json"], 200)
        self.assertIsNone(result["hsts"])


if __name__ == "__main__":
    unittest.main()
