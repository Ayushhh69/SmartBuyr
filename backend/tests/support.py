"""
Shared helpers for the product test files (kept out of conftest.py so the
original suite's setup stays as it was).

`@scenario` runs an async test in one event loop against a database:
  * an in-memory MongoDB double (mongomock) by default: no network, no server
  * a real MongoDB when TEST_MONGO_URL is set (used for the lock and
    concurrency tests against the real thing); each test gets its own
    throwaway database, dropped afterwards
The app is called in-process through httpx's ASGI transport.
"""
import asyncio
import functools
import os
import re
import time
import uuid
from datetime import datetime, timedelta

import httpx
import pytest

import database
import notifier
import ratelimit
from main import app
from providers import Offer, Registry, registry as app_registry

REAL_MONGO = os.environ.get("TEST_MONGO_URL", "")


class Ctx:
    def __init__(self, db, http, monkeypatch):
        self.db, self.http, self.monkeypatch = db, http, monkeypatch
        self.outbox = []
        self.send_delay = 0.0
        self.registry = app_registry

    def browser(self) -> httpx.AsyncClient:
        """A second, separate cookie jar: another browser profile."""
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    def enable_email(self, fail=False):
        self.monkeypatch.setenv("SMTP_HOST", "smtp.test.invalid")
        self.monkeypatch.setenv("SMTP_FROM", "alerts@smartbuyr.test")

        def fake_send(msg):
            if self.send_delay:
                time.sleep(self.send_delay)
            if fail:
                raise OSError("smtp down")
            self.outbox.append(msg)
        self.monkeypatch.setattr(notifier, "send_message", fake_send)

    def enable_fixture(self):
        self.monkeypatch.setenv("APP_ENV", "test")
        self.monkeypatch.setenv("SMARTBUYR_FIXTURE_PROVIDER", "1")
        self.monkeypatch.delenv("VERCEL", raising=False)
        self.monkeypatch.delenv("VERCEL_ENV", raising=False)
        self.registry.fixture.items.clear()
        self.registry.fixture.fail.clear()
        self.registry.fixture.calls.clear()
        self.registry.status.clear()
        self.registry._last_call.clear()
        return self.registry.fixture

    def mails_to(self, address):
        return [m for m in self.outbox if m["To"] == address]

    async def sign_in(self, email, http=None):
        """Request a code, read it from the captured email, verify. Returns the user."""
        http = http or self.http
        before = len(self.outbox)
        r = await http.post("/api/auth/request", json={"email": email})
        assert r.status_code == 200, r.text
        body = self.outbox[before].get_content()
        code = re.search(r"code is (\d{6})", body).group(1)
        r = await http.post("/api/auth/verify", json={"email": email, "code": code})
        assert r.status_code == 200, r.text
        return r.json()["user"]

    async def product(self, **over):
        doc = {"name": "Test Phone", "description": "d", "category": "c", "brand": "b", "image_url": None,
               "current_price": 1000.0, "lowest_price": 1000.0, "highest_price": 1000.0, "seller_prices": [],
               "store": "amazon", "store_id": "B0TEST0001", "url": "https://www.amazon.in/dp/B0TEST0001",
               "in_stock": True, "tracked": True, "fail_count": 0, "next_check_at": None,
               "created_at": datetime.utcnow(), "updated_at": datetime.utcnow()}
        doc.update(over)
        res = await self.db.products.insert_one(doc)
        return str(res.inserted_id)

    async def history(self, pid, points, seller="amazon", now=None):
        """points: [(days_ago, price)]"""
        now = now or datetime.utcnow()
        for days_ago, price in points:
            await self.db.price_history.insert_one({"product_id": pid, "seller_id": seller, "seller_name": seller.title(),
                                                    "price": price, "timestamp": now - timedelta(days=days_ago), "source": "test"})


def offer(store="amazon", store_id="B0TEST0001", title="Test Phone", price=1000.0, **kw):
    kw.setdefault("url", f"https://www.amazon.in/dp/{store_id}" if store == "amazon"
                  else f"https://www.flipkart.com/x/p/itmabc?pid={store_id}")
    return Offer(store=store, store_id=store_id, title=title, price=price, **kw)


def _client():
    if REAL_MONGO:
        from motor.motor_asyncio import AsyncIOMotorClient
        return AsyncIOMotorClient(REAL_MONGO, serverSelectionTimeoutMS=3000)
    from mongomock_motor import AsyncMongoMockClient
    return AsyncMongoMockClient()


def scenario(fn):
    """Turn `async def test_x(ctx)` into a pytest test with its own database, app client and outbox."""
    @functools.wraps(fn)
    def wrapper(monkeypatch):
        async def main():
            client = _client()
            name = f"smartbuyr_test_{uuid.uuid4().hex[:12]}"
            db = client[name]
            if REAL_MONGO:
                await database.ensure_indexes(db)
            else:
                # the double has no text indexes; the unique ones are what the code relies on
                await db.users.create_index("email", unique=True)
                await db.user_items.create_index([("user_id", 1), ("kind", 1), ("key", 1)], unique=True)
            monkeypatch.setattr(database, "db", db)
            monkeypatch.setattr(database, "client", client)
            monkeypatch.setenv("SECRET_KEY", "test-secret-key-not-a-real-one")
            monkeypatch.setenv("RATE_LIMIT_DISABLED", "1")
            for var in ("ADMIN_TOKEN", "CRON_SECRET", "APP_URL", "AFFILIATE_AMAZON_TAG", "AFFILIATE_FLIPKART_ID",
                        "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "APP_ENV", "SMARTBUYR_FIXTURE_PROVIDER", "COOKIE_SECURE"):
                monkeypatch.delenv(var, raising=False)
            ratelimit.reset_memory()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                try:
                    await fn(Ctx(db, http, monkeypatch))
                finally:
                    if REAL_MONGO:
                        await client.drop_database(name)
                    client.close()
        asyncio.run(main())
    # pytest must see only the fixtures the wrapper takes
    del wrapper.__wrapped__
    return wrapper


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeHTTP:
    """Stands in for `requests`: answers from a list of (matcher, response) and records every call."""

    def __init__(self):
        self.routes, self.calls = [], []

    def on(self, fragment, response):
        self.routes.append((fragment, response))
        return self

    def _answer(self, method, url, **kw):
        self.calls.append({"method": method, "url": url, **kw})
        for fragment, response in self.routes:
            if fragment in url:
                return response(self.calls[-1]) if callable(response) else response
        raise AssertionError(f"unexpected request to {url}")

    def get(self, url, **kw):
        return self._answer("GET", url, **kw)

    def post(self, url, **kw):
        return self._answer("POST", url, **kw)


__all__ = ["Ctx", "FakeHTTP", "FakeResponse", "Registry", "REAL_MONGO", "offer", "pytest", "scenario"]
