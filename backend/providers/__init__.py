"""
The registry: which price sources exist, which are configured, what the last
fetch from each one did, and which one answers for a store.

Order of preference per store: the store's own API, then the generic
price-data provider, then the page scraper. Under the test flag the fixture
replaces all of them.
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import Optional

from config import fixture_enabled
from providers.amazon_api import AmazonCreatorsProvider
from providers.base import (STORE_NAMES, STORES, Offer, Provider, ProviderError,  # noqa: F401
                            ProviderNotConfigured, RateLimited, offer_from_result)
from providers.fixture import FixtureProvider
from providers.flipkart_api import FlipkartAffiliateProvider
from providers.generic import GenericHTTPProvider
from providers.scraper import ScraperProvider

logger = logging.getLogger(__name__)

BACKOFF_BASE = 60          # seconds; doubles per consecutive failure
BACKOFF_MAX = 6 * 3600


def backoff_seconds(failures: int, base: int = BACKOFF_BASE, cap: int = BACKOFF_MAX) -> int:
    """0, base, 2*base, 4*base ... capped."""
    if failures <= 0:
        return 0
    return int(min(cap, base * (2 ** min(failures - 1, 20))))


class Registry:
    def __init__(self, providers=None, fixture=None):
        self.fixture = fixture or FixtureProvider()
        self._real = providers if providers is not None else [
            AmazonCreatorsProvider(), FlipkartAffiliateProvider(), GenericHTTPProvider(),
            ScraperProvider("amazon"), ScraperProvider("flipkart"),
        ]
        self.status = {}       # name -> dict
        self._last_call = {}   # name -> monotonic time of the last call

    # ── which provider ────────────────────────────────────────────────────────
    def all(self) -> list:
        return [self.fixture] + self._real if fixture_enabled() else list(self._real)

    def for_store(self, store: str) -> list:
        """Configured providers for a store, best first."""
        if fixture_enabled():
            return [self.fixture]
        return [p for p in self._real if store in p.stores and p.configured()]

    def uses_scraper(self, store: str) -> bool:
        chain = self.for_store(store)
        return bool(chain) and chain[0].kind == "scraper"

    # ── status ────────────────────────────────────────────────────────────────
    def _state(self, name: str) -> dict:
        return self.status.setdefault(name, {
            "last_attempt_at": None, "last_ok_at": None, "last_result": None,
            "last_error": None, "consecutive_failures": 0, "backoff_until": None,
        })

    def record(self, provider: Provider, result: str, error: Optional[str] = None,
               retry_after: Optional[float] = None, now: Optional[datetime] = None) -> dict:
        """result: ok | empty | failed | rate_limited"""
        now = now or datetime.utcnow()
        st = self._state(provider.name)
        st["last_attempt_at"] = now
        st["last_result"] = result
        if result in ("ok", "empty"):
            st.update(last_error=None, consecutive_failures=0, backoff_until=None)
            if result == "ok":
                st["last_ok_at"] = now
        else:
            st["consecutive_failures"] += 1
            st["last_error"] = (error or result)[:300]
            wait = backoff_seconds(st["consecutive_failures"])
            if retry_after:
                wait = max(wait, int(retry_after))
            st["backoff_until"] = now + timedelta(seconds=wait)
        return st

    def backing_off(self, provider: Provider, now: Optional[datetime] = None) -> bool:
        until = self._state(provider.name).get("backoff_until")
        return bool(until and until > (now or datetime.utcnow()))

    async def load_status(self, db):
        """Pick up what earlier processes recorded (each serverless call is a new process)."""
        if db is None:
            return
        try:
            async for doc in db.provider_status.find({}):
                name = doc.pop("_id")
                mine = self._state(name)
                if not mine["last_attempt_at"] or (doc.get("last_attempt_at") and doc["last_attempt_at"] > mine["last_attempt_at"]):
                    mine.update({k: doc.get(k) for k in mine})
        except Exception as e:
            logger.debug("provider status not loaded: %s", e)

    async def save_status(self, db, provider: Provider):
        if db is None:
            return
        try:
            await db.provider_status.update_one({"_id": provider.name}, {"$set": dict(self._state(provider.name))}, upsert=True)
        except Exception as e:
            logger.debug("provider status not saved: %s", e)

    def describe(self) -> list:
        """Per source: is it configured, and did its last fetch work. No secrets."""
        out = []
        for p in self.all():
            st = self._state(p.name)
            configured = p.configured()
            out.append({
                "name": p.name, "label": p.label, "kind": p.kind, "stores": list(p.stores),
                "configured": configured,
                "missing": [] if configured else p.missing(),
                "in_use_for": [s for s in p.stores if (self.for_store(s) or [None])[0] is p],
                "last_result": st["last_result"], "last_attempt_at": st["last_attempt_at"],
                "last_ok_at": st["last_ok_at"], "last_error": st["last_error"],
                "consecutive_failures": st["consecutive_failures"], "backoff_until": st["backoff_until"],
            })
        return out

    # ── calls ─────────────────────────────────────────────────────────────────
    async def _throttle(self, provider: Provider):
        """Per-source rate limit: at least min_interval seconds between two calls from this process."""
        last = self._last_call.get(provider.name)
        if last is not None and provider.min_interval > 0:
            wait = provider.min_interval - (time.monotonic() - last)
            if wait > 0:
                await asyncio.sleep(wait)
        self._last_call[provider.name] = time.monotonic()

    async def _run(self, provider: Provider, db, fn, *args, throttle=False):
        if throttle:
            await self._throttle(provider)
        try:
            out = await asyncio.to_thread(fn, *args)
        except RateLimited as e:
            self.record(provider, "rate_limited", str(e), e.retry_after)
            await self.save_status(db, provider)
            raise
        except Exception as e:
            self.record(provider, "failed", f"{type(e).__name__}: {e}")
            await self.save_status(db, provider)
            raise ProviderError(str(e)) from e
        self.record(provider, "ok" if out else "empty")
        await self.save_status(db, provider)
        return out

    async def lookup(self, store: str, store_id: str, db=None, throttle=False) -> Optional[Offer]:
        """One product from the best configured source. Raises ProviderError when no source could answer."""
        chain = self.for_store(store)
        if not chain:
            raise ProviderNotConfigured(f"No price source is configured for {STORE_NAMES.get(store, store)}")
        provider = chain[0]
        return await self._run(provider, db, provider.lookup, store, store_id, throttle=throttle)

    async def search(self, store: str, query: str, limit: int = 10, db=None) -> list:
        chain = self.for_store(store)
        if not chain:
            raise ProviderNotConfigured(f"No price source is configured for {STORE_NAMES.get(store, store)}")
        provider = chain[0]
        return await self._run(provider, db, provider.search, store, query, limit)


registry = Registry()
