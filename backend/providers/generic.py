"""
A generic price-data provider: any HTTP service that speaks the small contract
below can feed SmartBuyr, configured only by environment variables.

  PRICE_API_URL     base address, e.g. https://prices.example.com/v1
  PRICE_API_KEY     optional; sent as "Authorization: Bearer <key>"
  PRICE_API_STORES  optional; comma separated stores it covers (default: amazon,flipkart)

  GET {PRICE_API_URL}/search?store=amazon&q=<text>&limit=10  -> {"items": [item, ...]}
  GET {PRICE_API_URL}/product?store=amazon&id=<store id>     -> {"item": item}   (404 when unknown)

  item: {"id", "title", "price", "original_price", "url", "image_url",
         "in_stock", "rating", "review_count"}   price in rupees; only id and title are required
"""
from typing import Optional

import requests

from config import env
from links import store_of_url
from providers.base import STORES, Offer, Provider, ProviderError, ProviderNotConfigured, RateLimited

TIMEOUT = 10


def _num(v) -> Optional[float]:
    try:
        n = float(v)
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


class GenericHTTPProvider(Provider):
    name = "price_api"
    label = "Price-data HTTP provider"
    kind = "generic"
    min_interval = 1.0

    def __init__(self, http=None):
        self.http = http or requests

    @property
    def stores(self) -> tuple:
        named = [s.strip().lower() for s in env("PRICE_API_STORES").split(",") if s.strip()]
        return tuple(s for s in named if s in STORES) or STORES

    def missing(self) -> list:
        return [] if env("PRICE_API_URL").lower().startswith(("https://", "http://")) else ["PRICE_API_URL"]

    def configured(self) -> bool:
        return not self.missing()

    def _get(self, path: str, params: dict):
        if not self.configured():
            raise ProviderNotConfigured("PRICE_API_URL is not set")
        headers = {"Accept": "application/json"}
        if env("PRICE_API_KEY"):
            headers["Authorization"] = f"Bearer {env('PRICE_API_KEY')}"
        resp = self.http.get(f"{env('PRICE_API_URL').rstrip('/')}/{path}", params=params, headers=headers, timeout=TIMEOUT)
        if resp.status_code == 429:
            retry = None
            try:
                retry = float((getattr(resp, "headers", None) or {}).get("Retry-After"))
            except (TypeError, ValueError):
                pass
            raise RateLimited("The price provider is rate limiting", retry)
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise ProviderError(f"The price provider answered {resp.status_code}")
        try:
            body = resp.json()
        except ValueError:
            raise ProviderError("The price provider sent a response that is not JSON")
        return body if isinstance(body, dict) else None

    def _offer(self, store: str, item) -> Optional[Offer]:
        if not isinstance(item, dict) or not item.get("id") or not item.get("title"):
            return None
        price = _num(item.get("price"))
        original = _num(item.get("original_price"))
        url = item.get("url") or ""
        rating = _num(item.get("rating"))
        reviews = _num(item.get("review_count"))
        return Offer(
            store=store, store_id=str(item["id"]), title=str(item["title"]).strip(), price=price,
            original_price=original if original and price and original > price else None,
            url=url if store_of_url(url) == store else "",       # never keep a link that leaves the store
            image_url=item.get("image_url") if str(item.get("image_url") or "").startswith("https://") else None,
            in_stock=bool(item.get("in_stock", True)) and price is not None,
            rating=rating if rating and rating <= 5 else None, review_count=int(reviews) if reviews else None,
        )

    def search(self, store: str, query: str, limit: int = 10) -> list:
        body = self._get("search", {"store": store, "q": query, "limit": limit}) or {}
        return [o for o in (self._offer(store, i) for i in body.get("items") or []) if o]

    def lookup(self, store: str, store_id: str) -> Optional[Offer]:
        body = self._get("product", {"store": store, "id": store_id})
        return self._offer(store, body.get("item")) if body else None
