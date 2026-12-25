"""
A fixture price source FOR TESTS ONLY. It makes no network request: products
and prices are held in memory and set by the test (or, in a browser walk, by
the /api/test routes that exist only under the same flag).

It is used only when config.fixture_enabled() is true (APP_ENV=test and
SMARTBUYR_FIXTURE_PROVIDER=1, never on Vercel, never with APP_ENV=production).
When it is on it replaces every other source, so a test run cannot reach a store.
"""
from typing import Optional

from config import fixture_enabled
from providers.base import STORES, Offer, Provider, ProviderError, RateLimited


class FixtureProvider(Provider):
    name = "fixture"
    label = "Test fixture (not real prices)"
    kind = "fixture"
    stores = STORES
    min_interval = 0.0

    def __init__(self):
        self.items = {}        # (store, id) -> Offer
        self.fail = {}         # store -> "error" | "rate" while a test wants failures
        self.calls = []

    def configured(self) -> bool:
        return fixture_enabled()

    def put(self, offer: Offer) -> Offer:
        self.items[(offer.store, offer.store_id.upper())] = offer
        return offer

    def set_price(self, store: str, store_id: str, price, in_stock=None):
        offer = self.items[(store, store_id.upper())]
        offer.price = price
        if in_stock is not None:
            offer.in_stock = in_stock
        return offer

    def _guard(self, store: str):
        if not fixture_enabled():
            raise ProviderError("the fixture provider is disabled")
        mode = self.fail.get(store)
        if mode == "rate":
            raise RateLimited("fixture rate limit", 30)
        if mode:
            raise ProviderError("fixture failure")

    def search(self, store: str, query: str, limit: int = 10) -> list:
        self.calls.append(("search", store, query))
        self._guard(store)
        q = query.lower().strip()
        hits = [o for (s, i), o in self.items.items()
                if s == store and (q in o.title.lower() or q == i.lower())]
        return [Offer(**o.__dict__) for o in hits[:limit]]

    def lookup(self, store: str, store_id: str) -> Optional[Offer]:
        self.calls.append(("lookup", store, store_id))
        self._guard(store)
        o = self.items.get((store, store_id.upper()))
        return Offer(**o.__dict__) if o else None
