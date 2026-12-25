"""
Rate limiting for public endpoints: a fixed window per client address.

Counters live in MongoDB when it is connected (so the limit holds across
serverless instances) and in this process's memory otherwise.
"""
import time
from datetime import datetime, timedelta

from fastapi import HTTPException, Request

import database
from config import env_flag, on_vercel

_memory = {}        # (bucket, client, window) -> count


def reset_memory():
    _memory.clear()


def client_address(request: Request) -> str:
    """
    The caller's address. X-Forwarded-For is believed only behind a proxy we
    know sets it (Vercel, or TRUST_PROXY=1); otherwise anyone could spoof it.
    """
    if on_vercel() or env_flag("TRUST_PROXY"):
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


async def hit(bucket: str, client: str, limit: int, window_seconds: int) -> bool:
    """Count one request. True when it is within the limit."""
    window = int(time.time() // window_seconds)
    key = f"{bucket}:{client}:{window}"
    db = database.get_db()
    if db is not None:
        try:
            doc = await db.rate_limits.find_one_and_update(
                {"_id": key},
                {"$inc": {"n": 1}, "$setOnInsert": {"expires_at": datetime.utcnow() + timedelta(seconds=window_seconds * 2)}},
                upsert=True, return_document=True)
            return int(doc["n"]) <= limit
        except Exception:
            pass        # fall back to memory rather than fail the request
    if len(_memory) > 20000:
        _memory.clear()
    _memory[key] = _memory.get(key, 0) + 1
    return _memory[key] <= limit


def limit(bucket: str, max_requests: int, window_seconds: int = 60):
    """A FastAPI dependency: at most max_requests per window per client address."""
    async def dependency(request: Request):
        if env_flag("RATE_LIMIT_DISABLED"):
            return
        if not await hit(bucket, client_address(request), max_requests, window_seconds):
            raise HTTPException(429, "Too many requests. Wait a minute and try again.",
                                headers={"Retry-After": str(window_seconds)})
    return dependency
