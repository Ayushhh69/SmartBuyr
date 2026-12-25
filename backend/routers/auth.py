"""
/api/auth: sign in with a code or link sent by email, optional Google sign-in, sign out.
"""
import asyncio
import base64
import json
import logging
import secrets
import time
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

import auth
import notifier
from config import app_url, env
from database import get_db, require_db
from ratelimit import limit

router = APIRouter()
logger = logging.getLogger(__name__)
http = requests          # tests replace this; nothing else in the module makes a network call

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
OAUTH_COOKIE = "sb_oauth"


class RequestCode(BaseModel):
    email: str


class Verify(BaseModel):
    email: Optional[str] = None
    code: Optional[str] = None
    token: Optional[str] = None


def google_enabled() -> bool:
    return bool(env("GOOGLE_CLIENT_ID") and env("GOOGLE_CLIENT_SECRET") and auth.auth_available())


def google_redirect_uri() -> str:
    return env("GOOGLE_REDIRECT_URI") or (f"{app_url()}/api/auth/google/callback" if app_url() else "")


@router.get("/me")
async def me(request: Request):
    """Who is signed in. Never an error: an anonymous visitor gets user: null."""
    user = await auth.optional_user(request)
    return {
        "user": auth.public_user(user) if user else None,
        "email_sign_in": bool(get_db() is not None and auth.auth_available() and notifier.email_configured()),
        "google_sign_in": bool(get_db() is not None and google_enabled() and google_redirect_uri()),
    }


@router.post("/request", dependencies=[Depends(limit("auth_request", 5, 300))])
async def request_code(data: RequestCode):
    """Email a 6-digit code (and a link) that signs the address in. Receiving it is what verifies the address."""
    db = require_db()
    email = auth.normalise_email(data.email or "")
    if not notifier.is_valid_email(email):
        raise HTTPException(422, "Enter a valid email address")
    if not auth.auth_available():
        raise HTTPException(503, "Sign-in is not configured on this server (SECRET_KEY is not set)")
    if not notifier.email_configured():
        raise HTTPException(503, "Sign-in by email is not available: this server cannot send email (SMTP is not set up)")
    now = datetime.utcnow()
    pending = await db.login_codes.find_one({"_id": email})
    if pending and pending.get("sent_at") and (now - pending["sent_at"]).total_seconds() < auth.RESEND_SECONDS:
        raise HTTPException(429, "A code was sent a moment ago. Check your inbox, or wait half a minute.")
    code, token = auth.new_code(), secrets.token_urlsafe(32)
    await db.login_codes.replace_one({"_id": email}, {
        "_id": email, "code_hash": auth.digest(f"{email}:{code}"), "token_hash": auth.digest(token),
        "expires_at": now + timedelta(minutes=auth.CODE_MINUTES), "attempts": 0, "sent_at": now,
    }, upsert=True)
    lines = [f"Your SmartBuyr sign-in code is {code}", "",
             f"It works for {auth.CODE_MINUTES} minutes and only once."]
    if app_url():
        lines += ["", "Or open this link in the browser you are signing in from:",
                  f"{app_url()}/?view=signin&token={token}"]
    lines += ["", "If you did not ask to sign in, ignore this email: nothing happens without the code."]
    try:
        await asyncio.to_thread(notifier.send_text_email, email, f"{code} is your SmartBuyr sign-in code", "\n".join(lines))
    except Exception as e:
        logger.error("sign-in email could not be sent (%s: %s)", type(e).__name__, e)
        await db.login_codes.delete_one({"_id": email})
        raise HTTPException(502, "The sign-in email could not be sent. Try again in a minute.")
    return {"sent": True, "expires_in_minutes": auth.CODE_MINUTES}


@router.post("/verify", dependencies=[Depends(limit("auth_verify", 20, 300))])
async def verify(data: Verify, request: Request, response: Response):
    """Exchange the emailed code (with the address) or the link token for a session cookie."""
    db = require_db()
    now = datetime.utcnow()
    if data.token:
        pending = await db.login_codes.find_one({"token_hash": auth.digest(data.token)})
        if not pending or pending["expires_at"] < now:
            raise HTTPException(400, "This sign-in link has expired or was already used. Ask for a new one.")
    else:
        email = auth.normalise_email(data.email or "")
        code = "".join(c for c in (data.code or "") if c.isdigit())
        if not email or len(code) != 6:
            raise HTTPException(422, "Enter the 6-digit code from the email")
        pending = await db.login_codes.find_one({"_id": email})
        if not pending or pending["expires_at"] < now:
            raise HTTPException(400, "That code has expired. Ask for a new one.")
        if pending.get("attempts", 0) >= auth.MAX_CODE_ATTEMPTS:
            await db.login_codes.delete_one({"_id": email})
            raise HTTPException(400, "Too many wrong codes. Ask for a new one.")
        if not secrets.compare_digest(pending["code_hash"], auth.digest(f"{email}:{code}")):
            await db.login_codes.update_one({"_id": email}, {"$inc": {"attempts": 1}})
            raise HTTPException(400, "That code is not right. Check the email and try again.")
    # single use: only the caller that deletes the pending record gets the session
    gone = await db.login_codes.delete_one({"_id": pending["_id"], "token_hash": pending["token_hash"]})
    if gone.deleted_count != 1:
        raise HTTPException(400, "This sign-in link has expired or was already used. Ask for a new one.")
    user = await auth.find_or_create_user(db, pending["_id"])
    await auth.start_session(db, response, user, request)
    return {"user": auth.public_user(user)}


@router.post("/logout")
async def logout(request: Request, response: Response):
    db = get_db()
    token = request.cookies.get(auth.COOKIE)
    if db is not None and token and auth.auth_available():
        try:
            await db.sessions.delete_one({"_id": auth.digest(token)})
        except Exception as e:
            logger.error("session not deleted: %s", e)
    auth.clear_cookie(response)
    return {"signed_out": True}


# ── Google (optional; enabled by GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET) ───
def _signed(value: str) -> str:
    return f"{value}.{auth.digest('oauth:' + value)}"


def _unsigned(cookie: Optional[str]) -> Optional[str]:
    if not cookie or "." not in cookie:
        return None
    value, sig = cookie.rsplit(".", 1)
    return value if secrets.compare_digest(sig, auth.digest("oauth:" + value)) else None


@router.get("/google/start", dependencies=[Depends(limit("auth_google", 20, 300))])
async def google_start():
    require_db()
    if not google_enabled() or not google_redirect_uri():
        raise HTTPException(503, "Google sign-in is not configured on this server")
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    target = GOOGLE_AUTH + "?" + urlencode({
        "client_id": env("GOOGLE_CLIENT_ID"), "redirect_uri": google_redirect_uri(), "response_type": "code",
        "scope": "openid email", "state": state, "nonce": nonce, "prompt": "select_account",
    })
    response = RedirectResponse(target, status_code=302)
    response.set_cookie(OAUTH_COOKIE, _signed(f"{state}:{nonce}"), max_age=600, httponly=True, samesite="lax",
                        secure=auth.cookie_secure(), path="/api/auth/google")
    return response


def read_id_token(id_token: str, nonce: str) -> dict:
    """
    The claims of an ID token received directly from Google's token endpoint
    over TLS. Google's OpenID Connect guide allows skipping the signature check
    in exactly that case; issuer, audience, expiry and nonce are still checked.
    """
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception:
        raise HTTPException(502, "Google sent an ID token that could not be read")
    if claims.get("iss") not in GOOGLE_ISSUERS or claims.get("aud") != env("GOOGLE_CLIENT_ID"):
        raise HTTPException(400, "The Google sign-in was not issued for this site")
    if float(claims.get("exp") or 0) < time.time() or claims.get("nonce") != nonce:
        raise HTTPException(400, "The Google sign-in has expired. Try again.")
    if not claims.get("sub") or not claims.get("email") or claims.get("email_verified") not in (True, "true"):
        raise HTTPException(400, "Google has not verified this account's email address, so it cannot be used to sign in")
    return claims


@router.get("/google/callback")
async def google_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    db = require_db()
    if not google_enabled():
        raise HTTPException(503, "Google sign-in is not configured on this server")
    saved = _unsigned(request.cookies.get(OAUTH_COOKIE))
    home = (app_url() or "") + "/?view=account"
    if error or not code or not saved or ":" not in saved:
        return RedirectResponse(home + "&signin=failed", status_code=302)
    want_state, nonce = saved.split(":", 1)
    if not secrets.compare_digest(want_state, state):
        raise HTTPException(400, "The Google sign-in did not start in this browser. Try again.")
    try:
        resp = await asyncio.to_thread(http.post, GOOGLE_TOKEN, data={
            "code": code, "client_id": env("GOOGLE_CLIENT_ID"), "client_secret": env("GOOGLE_CLIENT_SECRET"),
            "redirect_uri": google_redirect_uri(), "grant_type": "authorization_code"}, timeout=10)
        body = resp.json() if resp.status_code == 200 else {}
    except Exception as e:
        logger.error("Google token exchange failed: %s", e)
        body = {}
    if not body.get("id_token"):
        raise HTTPException(502, "Google did not complete the sign-in. Try again.")
    claims = read_id_token(body["id_token"], nonce)
    user = await auth.find_or_create_user(db, claims["email"], google_sub=str(claims["sub"]))
    response = RedirectResponse(home, status_code=302)
    await auth.start_session(db, response, user, request)
    response.delete_cookie(OAUTH_COOKIE, path="/api/auth/google")
    return response
