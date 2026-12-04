"""Instant operator alerts in Telegram about new pilot applications and business requests.

Optional: enabled only when both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set.
Endpoints schedule ``send_alert`` in ``BackgroundTasks``, so it runs after the
response has been sent. It never raises: a missing configuration, an HTTP error,
a Telegram error or a timeout is only logged as a warning. The bot token is part
of the API URL, so neither the URL nor exception texts are ever logged.

Messages are short plain text without contact details or comments: the operator
opens the admin panel for those.
"""
from __future__ import annotations

import asyncio
import logging

import httpx

from config import settings

logger = logging.getLogger("qosyu.telegram_notify")

API_URL = "https://api.telegram.org/bot{token}/sendMessage"
TIMEOUT_S = 3.5
MAX_FIELD = 80

_warned_unconfigured = False


def enabled() -> bool:
    return bool(settings.TELEGRAM_BOT_TOKEN.strip() and settings.TELEGRAM_CHAT_ID.strip())


def _field(value) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= MAX_FIELD else text[: MAX_FIELD - 1] + "…"


def _enum_value(value) -> str:
    return str(getattr(value, "value", value))


def pilot_text(application) -> str:
    return (f"🆕 Новая заявка на пилот #{application.id}\n"
            f"Заведение: {_field(application.company_name)}\n"
            f"Язык: {_field(application.language)}\n"
            "Контакт и комментарий — в админ-панели.")


def request_text(request, company_name: str) -> str:
    return (f"🆕 Новая заявка на вывоз #{request.id}\n"
            f"Компания: {_field(company_name)}\n"
            f"Сырьё: {_field(_enum_value(request.waste_type))}, {request.weight_kg:g} кг")


async def send_alert(text: str, *, transport: httpx.AsyncBaseTransport | None = None) -> bool:
    """Send ``text`` to the operator chat. True on success; never raises."""
    global _warned_unconfigured
    if not enabled():
        if not _warned_unconfigured:
            _warned_unconfigured = True
            logger.warning("Telegram alerts are off: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set")
        return False
    url = API_URL.format(token=settings.TELEGRAM_BOT_TOKEN.strip())
    payload = {"chat_id": settings.TELEGRAM_CHAT_ID.strip(), "text": text,
               "disable_web_page_preview": True}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport) as client:
            # Hard cap on top of the per-phase httpx timeouts.
            response = await asyncio.wait_for(client.post(url, json=payload), TIMEOUT_S + 0.5)
    except asyncio.TimeoutError:
        logger.warning("Telegram alert not sent: timeout after %.1f s", TIMEOUT_S)
        return False
    except Exception as exc:  # an alert must never break the request
        logger.warning("Telegram alert not sent: %s", type(exc).__name__)
        return False
    if response.status_code != 200:
        try:
            description = str(response.json().get("description", ""))[:200]
        except Exception:
            description = ""
        logger.warning("Telegram alert not sent: HTTP %s %s", response.status_code, description)
        return False
    return True
