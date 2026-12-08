"""Installable site (PWA) and the Android Digital Asset Links.

The site can be added to the home screen (manifest + an offline-page service worker).
/.well-known/assetlinks.json names the Android app (mobile/) and its signing key, so
Android can trust links between qosyu.com and the app (App Links).
"""
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse

from config import settings

STATIC = Path(__file__).resolve().parent / "static"
router = APIRouter(include_in_schema=False)


def asset_links() -> list[dict]:
    fingerprints = [f.strip().upper() for f in settings.ANDROID_CERT_SHA256.split(",") if f.strip()]
    if not fingerprints:
        return []
    return [{
        "relation": ["delegate_permission/common.handle_all_urls"],
        "target": {
            "namespace": "android_app",
            "package_name": settings.ANDROID_PACKAGE.strip(),
            "sha256_cert_fingerprints": fingerprints,
        },
    }]


@router.get("/.well-known/assetlinks.json")
async def assetlinks():
    return JSONResponse(asset_links(), headers={"Cache-Control": "public, max-age=3600"})


@router.get("/manifest.webmanifest")
async def web_manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json",
                        headers={"Cache-Control": "public, max-age=3600"})


@router.get("/sw.js")
async def service_worker():
    # Served from the root so it controls the whole site; never cached, so updates arrive at once.
    return FileResponse(STATIC / "js" / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


@router.get("/offline")
async def offline_page():
    return FileResponse(STATIC / "offline.html", media_type="text/html",
                        headers={"Cache-Control": "public, max-age=3600"})
