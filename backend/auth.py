"""
Accounts: sign-in by a code or link sent to the email address (which is what
verifies the address), sessions in an http-only cookie, and the dependencies
the routers use to find out who is calling.

Nothing secret is stored as-is: sign-in codes, link tokens and session tokens
are kept only as HMAC-SHA256 digests keyed with SECRET_KEY.
"""
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta
from typing import Optional

from bson import ObjectId
from fastapi import HTTPException, Request, Response

import database
from config import DEFAULT_ORIGINS, allowed_origins, app_url, env, env_flag, env_int, is_production  # noqa: F401

logger = logging.getLogger(__name__)

COOKIE = "sb_session"
SESSION_DAYS = 30
CODE_MINUTES = 15
MAX_CODE_ATTEMPTS = 5
RESEND_SECONDS = 30
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

_dev_secret = None


def secret_key() -> Optional[bytes]:
    """SECRET_KEY, or (outside production only) a random key that lasts for this process."""
    global _dev_secret
    key = env("SECRET_KEY")
    if key:
        return key.encode()
    if is_production():
        return None
    if _dev_secret is None:
        _dev_secret = secrets.token_bytes(32)
        logger.warning("SECRET_KEY is not set: using a temporary key; sessions end when this process stops")
    return _dev_secret


def auth_available() -> bool:
    return secret_key() is not None


def digest(value: str) -> str:
    key = secret_key()
    if key is None:
        raise HTTPException(503, "Sign-in is not configured on this server (SECRET_KEY is not set)")
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()


def normalise_email(address: str) -> str:
    return address.strip().lower()


def new_code() -> str:
    return f"{secrets.randbelow(1000000):06d}"


def cookie_secure() -> bool:
    if env("COOKIE_SECURE"):
        return env_flag("COOKIE_SECURE")
    return is_production() or app_url().startswith("https://")


def origin_trusted(request: Request) -> bool:
    """
    For requests that change something: a browser always sends Origin on those,
    and it must be this site or an allowed origin. Without this a page on
    another site could act with the visitor's cookie.
    """
    origin = request.headers.get("origin")
    if not origin:
        return True
    origin = origin.rstrip("/")
    own = f"{request.url.scheme}://{request.headers.get('host', '')}"
    return origin == own or origin in allowed_origins() or (bool(app_url()) and origin == app_url())


def public_user(user: dict) -> dict:
    return {"id": str(user["_id"]), "email": user["email"], "email_verified": bool(user.get("email_verified")),
            "created_at": user.get("created_at"), "google": bool(user.get("google_sub"))}


async def start_session(db, response: Response, user: dict, request: Optional[Request] = None) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    await db.sessions.insert_one({
        "_id": digest(token), "user_id": user["_id"], "created_at": now,
        "expires_at": now + timedelta(days=SESSION_DAYS),
    })
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=cookie_secure(), path="/")
    return token


def clear_cookie(response: Response):
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=cookie_secure())


async def optional_user(request: Request) -> Optional[dict]:
    """The signed-in user, or None. Never raises."""
    db = database.get_db()
    token = request.cookies.get(COOKIE)
    if db is None or not token or secret_key() is None:
        return None
    if request.method not in SAFE_METHODS and not origin_trusted(request):
        return None
    try:
        session = await db.sessions.find_one({"_id": digest(token)})
        if not session or session.get("expires_at") is None or session["expires_at"] < datetime.utcnow():
            return None
        return await db.users.find_one({"_id": session["user_id"]})
    except Exception as e:
        logger.error("session lookup failed: %s", e)
        return None


async def require_user(request: Request) -> dict:
    """The signed-in user. 503 without a database, 401 without a session."""
    database.require_db()
    user = await optional_user(request)
    if not user:
        raise HTTPException(401, "Sign in to do this")
    return user


def user_id_of(user: dict) -> str:
    return str(user["_id"])


async def find_or_create_user(db, email: str, google_sub: Optional[str] = None) -> dict:
    """The account for a verified address (created on first sign-in)."""
    email = normalise_email(email)
    user = None
    if google_sub:
        user = await db.users.find_one({"google_sub": google_sub})
    if not user:
        user = await db.users.find_one({"email": email})
    now = datetime.utcnow()
    if user:
        update = {"email_verified": True, "last_login_at": now}
        if google_sub and not user.get("google_sub"):
            update["google_sub"] = google_sub
        await db.users.update_one({"_id": user["_id"]}, {"$set": update})
        user.update(update)
        return user
    doc = {"email": email, "email_verified": True, "created_at": now, "last_login_at": now}
    if google_sub:
        doc["google_sub"] = google_sub
    result = await db.users.insert_one(doc)
    doc["_id"] = result.inserted_id
    return doc


def is_object_id(value) -> bool:
    return isinstance(value, str) and ObjectId.is_valid(value)


# ── admin ─────────────────────────────────────────────────────────────────────
def admin_token_ok(supplied: Optional[str]) -> bool:
    """Constant-time check of X-Admin-Token against the ADMIN_TOKEN environment variable."""
    expected = env("ADMIN_TOKEN")
    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.encode(), expected.encode())


def require_admin(supplied: Optional[str]):
    if not env("ADMIN_TOKEN"):
        raise HTTPException(503, "Admin endpoint disabled: ADMIN_TOKEN is not set")
    if not admin_token_ok(supplied):
        raise HTTPException(401, "Invalid or missing X-Admin-Token")
