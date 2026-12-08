import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from auth import get_password_hash
from config import settings
from database import async_session_maker, engine
from models import Base, User, UserRole
from migrations import upgrade_schema
from routers import (
    admin,
    ai,
    analytics,
    auth,
    chat,
    clustering,
    marketplace,
    maps,
    recycler,
    requests,
    telegram_bot,
    public,
)
from public_pages import frontend, legal, not_found_page, robots_txt, sitemap_xml
import pwa
from security import (
    BodySizeLimitMiddleware,
    PayloadTooLargeError,
    SecurityHeadersMiddleware,
    rate_limiter,
)

logger = logging.getLogger("qosyu")
logging.basicConfig(level=logging.INFO)


async def _bootstrap_admin():
    """Создаёт администратора из ADMIN_EMAIL/ADMIN_PASSWORD, если его ещё нет."""
    if not settings.ADMIN_EMAIL or not settings.ADMIN_PASSWORD:
        return
    async with async_session_maker() as db:
        result = await db.execute(select(User).where(User.email == settings.ADMIN_EMAIL.lower()))
        if result.scalar_one_or_none() is None:
            db.add(
                User(
                    email=settings.ADMIN_EMAIL.lower(),
                    hashed_password=get_password_hash(settings.ADMIN_PASSWORD),
                    company_name="QOSYU Admin",
                    role=UserRole.ADMIN,
                )
            )
            await db.commit()
            logger.info("Создан администратор %s", settings.ADMIN_EMAIL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        # DATABASE_SCHEMA is a validated identifier. A private schema keeps the
        # application tables separate from Supabase's public Data API.
        await conn.execute(text("SELECT pg_advisory_xact_lock(71609521)"))
        await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{settings.DATABASE_SCHEMA}"'))
        await conn.run_sync(Base.metadata.create_all, checkfirst=True)
        await upgrade_schema(conn, settings.DATABASE_SCHEMA)
        if settings.DATABASE_SCHEMA != "public":
            await conn.execute(text(f'REVOKE ALL ON SCHEMA "{settings.DATABASE_SCHEMA}" FROM PUBLIC'))
            for table in Base.metadata.sorted_tables:
                await conn.execute(text(
                    f'ALTER TABLE "{settings.DATABASE_SCHEMA}"."{table.name}" ENABLE ROW LEVEL SECURITY'
                ))
    await rate_limiter.init()
    await _bootstrap_admin()

    bot_task = None
    if settings.TELEGRAM_BOT_TOKEN:
        bot_task = asyncio.create_task(telegram_bot.run_bot())
    else:
        logger.info("TELEGRAM_BOT_TOKEN не задан — бот не запускается")

    yield

    if bot_task:
        bot_task.cancel()
    await rate_limiter.close()
    await engine.dispose()


app = FastAPI(
    title="QOSYU API",
    description="Цифровая платформа первой мили экологической логистики",
    version="1.0.0",
    lifespan=lifespan,
    # На проде схема API не публикуется (см. API_DOCS_ENABLED); ReDoc не используется.
    docs_url="/docs" if settings.api_docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
)

# --- Middleware (порядок: снаружи внутрь) ---
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=1024)
if settings.trusted_hosts != ["*"]:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )


@app.exception_handler(PayloadTooLargeError)
async def payload_too_large_handler(request: Request, exc: PayloadTooLargeError):
    return JSONResponse(status_code=413, content={"detail": "Тело запроса слишком большое"})


_API_PREFIXES = (
    "/auth", "/requests", "/recycler", "/clustering", "/analytics",
    "/chat", "/marketplace", "/admin", "/ai", "/maps", "/public", "/static",
)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if (
        exc.status_code == 404
        and request.method == "GET"
        and "text/html" in (request.headers.get("accept") or "")
        and not request.url.path.startswith(_API_PREFIXES)
    ):
        lang = request.query_params.get("lang", "ru")
        return HTMLResponse(not_found_page(lang), status_code=404)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    # Не раскрываем стектрейсы и внутренности наружу
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Внутренняя ошибка сервера"})


# --- Роутеры API ---
app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(requests.router, prefix="/requests", tags=["requests"])
app.include_router(recycler.router, prefix="/recycler", tags=["recycler"])
app.include_router(clustering.router, prefix="/clustering", tags=["clustering"])
app.include_router(analytics.router, prefix="/analytics", tags=["analytics"])
app.include_router(chat.router)
app.include_router(marketplace.router)
app.include_router(admin.router)
app.include_router(ai.router)
app.include_router(maps.router)
app.include_router(public.router)
app.include_router(pwa.router)


@app.get("/health", tags=["service"])
async def health():
    return {"status": "ok"}


@app.get("/ready", tags=["service"])
async def ready():
    try:
        async with asyncio.timeout(5):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ok"}


# --- Статика и фронтенд ---
class CachedStaticFiles(StaticFiles):
    """Статика с кэшированием в браузере (у файлов есть ETag для инвалидации)."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers.setdefault("Cache-Control", "public, max-age=3600")
        return response


app.mount("/static", CachedStaticFiles(directory="static"), name="static")


@app.get("/", include_in_schema=False)
async def serve_frontend(lang: str = "ru"):
    return HTMLResponse(frontend(lang))


@app.get("/privacy", include_in_schema=False)
async def privacy_page(lang: str = "ru"):
    return HTMLResponse(legal("privacy", lang))


@app.get("/terms", include_in_schema=False)
async def terms_page(lang: str = "ru"):
    return HTMLResponse(legal("terms", lang))


@app.get("/robots.txt", include_in_schema=False)
async def robots():
    return PlainTextResponse(robots_txt(), headers={"Cache-Control": "public, max-age=3600"})


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap():
    return Response(
        sitemap_xml(),
        media_type="application/xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )
