"""Installable app: PWA files and Android Digital Asset Links."""
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from config import settings

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
FINGERPRINT = "26:95:A9:29:CA:77:F3:0E:1E:F3:BB:B9:0E:4C:34:E8:1E:50:45:81:20:CC:3F:B5:3C:A4:B3:32:E0:F9:0D:74"


class PwaRoutesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from main import app

        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_asset_links_name_the_app_and_its_key(self):
        with patch.object(settings, "ANDROID_CERT_SHA256", ""):
            self.assertEqual((await self.client.get("/.well-known/assetlinks.json")).json(), [])
        with patch.object(settings, "ANDROID_CERT_SHA256", f" {FINGERPRINT.lower()} ,"):
            response = await self.client.get("/.well-known/assetlinks.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/json")
        [statement] = response.json()
        self.assertEqual(statement["relation"], ["delegate_permission/common.handle_all_urls"])
        self.assertEqual(statement["target"], {"namespace": "android_app", "package_name": "com.qosyu.app",
                                               "sha256_cert_fingerprints": [FINGERPRINT]})

    async def test_manifest_service_worker_and_offline_page(self):
        manifest = await self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest.headers["content-type"], "application/manifest+json")
        data = manifest.json()
        self.assertEqual(data["start_url"], "/?source=pwa")
        self.assertEqual(data["display"], "standalone")
        self.assertIn("maskable", {icon["purpose"] for icon in data["icons"]})
        for icon in data["icons"]:
            self.assertTrue((STATIC / icon["src"].removeprefix("/static/")).is_file(), icon["src"])

        worker = await self.client.get("/sw.js")
        self.assertEqual(worker.status_code, 200)
        self.assertIn("javascript", worker.headers["content-type"])
        self.assertEqual(worker.headers["cache-control"], "no-cache")
        # Everything the worker precaches must exist, or its install fails.
        precache = json.loads(re.search(r"PRECACHE = (\[.*?\]);", worker.text).group(1).replace("OFFLINE_URL", '"/offline"'))
        for url in precache:
            self.assertEqual((await self.client.get(url)).status_code, 200, url)

        page = await self.client.get("/")
        self.assertIn('<link rel="manifest" href="/manifest.webmanifest" />', page.text)

    def test_render_publishes_the_same_fingerprint(self):
        root = Path(__file__).resolve().parents[1]
        if not (root / "render.yaml").is_file() or not (root / "mobile").is_dir():
            self.skipTest("repository files are not mounted (integration container)")
        render = (root / "render.yaml").read_text()
        self.assertIn(f'value: "{FINGERPRINT}"', render)
        configure = (root / "mobile/tool/configure_android.py").read_text()
        self.assertIn('APPLICATION_ID = "com.qosyu.app"', configure)
        self.assertEqual(settings.ANDROID_PACKAGE, "com.qosyu.app")


if __name__ == "__main__":
    unittest.main()
