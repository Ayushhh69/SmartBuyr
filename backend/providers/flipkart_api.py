"""
Flipkart Affiliate API adapter, written against the published API documentation:

  search   GET https://affiliate-api.flipkart.net/affiliate/1.0/search.json?query=...&resultCount=N  (N <= 10)
  product  GET https://affiliate-api.flipkart.net/affiliate/1.0/product.json?id=<product id>
  headers  Fk-Affiliate-Id, Fk-Affiliate-Token

A search answers {"productInfoList": [{"productBaseInfoV1": {...}}, ...]}; a
product answers the same object without the list.

NOT VERIFIED AGAINST THE REAL API: no credentials were available when this was
written, and whether Flipkart still issues tokens could not be confirmed. It is
tested only against fixtures shaped like the documented responses.
"""
from typing import Optional

import requests

from config import env
from links import store_of_url
from providers.base import Offer, Provider, ProviderError, ProviderNotConfigured, RateLimited

TIMEOUT = 10


class FlipkartAffiliateProvider(Provider):
    name = "flipkart_api"
    label = "Flipkart Affiliate API"
    kind = "api"
    stores = ("flipkart",)
    min_interval = 0.2

    def __init__(self, http=None):
        self.http = http or requests

    def _settings(self) -> dict:
        return {
            "id": env("FLIPKART_AFFILIATE_ID"), "token": env("FLIPKART_AFFILIATE_TOKEN"),
            "base": env("FLIPKART_AFFILIATE_API_BASE", "https://affiliate-api.flipkart.net/affiliate/1.0").rstrip("/"),
        }

    def missing(self) -> list:
        s = self._settings()
        return [n for k, n in (("id", "FLIPKART_AFFILIATE_ID"), ("token", "FLIPKART_AFFILIATE_TOKEN")) if not s[k]]

    def configured(self) -> bool:
        return not self.missing()

    def _get(self, path: str, params: dict):
        if not self.configured():
            raise ProviderNotConfigured("Flipkart Affiliate API keys are not set")
        s = self._settings()
        resp = self.http.get(f"{s['base']}/{path}", params=params, timeout=TIMEOUT, headers={
            "Fk-Affiliate-Id": s["id"], "Fk-Affiliate-Token": s["token"], "Accept": "application/json",
        })
        if resp.status_code == 429:
            raise RateLimited("Flipkart is rate limiting")
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise ProviderError(f"Flipkart {path} failed ({resp.status_code})")
        try:
            body = resp.json()
        except ValueError:
            raise ProviderError("Flipkart sent a response that is not JSON")
        return body if isinstance(body, dict) else None

    def search(self, store: str, query: str, limit: int = 10) -> list:
        body = self._get("search.json", {"query": query, "resultCount": max(1, min(10, limit))}) or {}
        items = body.get("productInfoList") or body.get("products") or []
        return [o for o in (parse_product(i) for i in items) if o]

    def lookup(self, store: str, store_id: str) -> Optional[Offer]:
        body = self._get("product.json", {"id": store_id})
        return parse_product(body) if body else None


def _amount(node) -> Optional[float]:
    try:
        amount = float((node or {}).get("amount"))
        return amount if amount > 0 else None
    except (TypeError, ValueError):
        return None


def parse_product(entry: dict) -> Optional[Offer]:
    base = (entry or {}).get("productBaseInfoV1") if isinstance(entry, dict) else None
    if not isinstance(base, dict) or not base.get("productId"):
        return None
    # The special price is what a shopper pays when there is one; otherwise the selling price.
    price = _amount(base.get("flipkartSpecialPrice")) or _amount(base.get("flipkartSellingPrice"))
    mrp = _amount(base.get("maximumRetailPrice"))
    images = base.get("imageUrls") or {}
    image = images.get("400x400") or images.get("800x800") or images.get("200x200") or next(iter(images.values()), None)
    url = base.get("productUrl") or ""
    return Offer(
        store="flipkart", store_id=str(base["productId"]).upper(), title=(base.get("title") or "").strip() or str(base["productId"]),
        price=price, original_price=mrp if mrp and price and mrp > price else None,
        url=url if store_of_url(url) == "flipkart" else "",
        image_url=image, in_stock=bool(base.get("inStock", True)) and price is not None,
    )
