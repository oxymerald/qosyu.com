"""Одноразовые коды привязки Telegram-аккаунта к веб-аккаунту.

Код живёт 10 минут, хранится в Redis (fallback — память процесса),
удаляется при использовании. 10 символов из 32 (~50 бит) не подобрать перебором,
а попытки ввода ещё и ограничены на стороне бота.
"""

import secrets
import time

from security import rate_limiter

CODE_TTL_SECONDS = 600
_local: dict[str, tuple[int, float]] = {}


ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # без 0/O и 1/I
CODE_LENGTH = 10


def _generate_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


async def issue(user_id: int) -> str:
    code = _generate_code()
    redis = rate_limiter._redis
    if redis is not None:
        try:
            await redis.set(f"tg-link:{code}", str(user_id), ex=CODE_TTL_SECONDS)
            return code
        except Exception:
            pass
    now = time.monotonic()
    # подчистка просроченных
    for key in [k for k, (_, exp) in _local.items() if exp < now]:
        _local.pop(key, None)
    _local[code] = (user_id, now + CODE_TTL_SECONDS)
    return code


async def redeem(code: str) -> int | None:
    code = code.strip().upper()
    if len(code) != CODE_LENGTH or any(char not in ALPHABET for char in code):
        return None
    redis = rate_limiter._redis
    if redis is not None:
        try:
            key = f"tg-link:{code}"
            # Атомарно: один код нельзя использовать дважды параллельными запросами.
            value = await redis.getdel(key)
            return int(value) if value is not None else None
        except Exception:
            pass
    entry = _local.pop(code, None)
    if entry is None:
        return None
    user_id, expires = entry
    if time.monotonic() > expires:
        return None
    return user_id
