"""
Amazon adapter, written against the Amazon Creators API.

The Product Advertising API 5.0 this project first planned for has been
deprecated by Amazon (its documentation now redirects to a notice telling
callers to migrate to the Creators API), so this adapter targets the
replacement:

  token   POST {token_url}  JSON {grant_type: client_credentials, client_id,
                                  client_secret, scope: "creatorsapi::default"}
          -> {access_token, token_type: "bearer", expires_in}
  items   POST {base}/catalog/v1/getItems     {itemIds, itemIdType: "ASIN", marketplace, partnerTag, resources}
  search  POST {base}/catalog/v1/searchItems  {keywords, itemCount, marketplace, partnerTag, resources}
          headers: Authorization: Bearer <token>, x-marketplace: www.amazon.in

NOT VERIFIED AGAINST THE REAL API: no credentials were available when this was
written. It is tested only against fixtures shaped like the documented
responses. The documentation itself disagrees on the GetItems wrapper key
(`itemsResult` on one page, `itemResults` on another), so both are accepted.
"""
import time
from typing import Optional

import requests

from config import env
from links import store_of_url
from providers.base import Offer, Provider, ProviderError, ProviderNotConfigured, RateLimited

RESOURCES = [
    "itemInfo.title", "images.primary.large",
    "offersV2.listings.price", "offersV2.listings.availability",
]
TIMEOUT = 10


class AmazonCreatorsProvider(Provider):
    name = "amazon_api"
    label = "Amazon Creators API"
    kind = "api"
    stores = ("amazon",)
    min_interval = 1.1   # the documented starting limit is 1 request per second

    def __init__(self, http=None):
        self.http = http or requests
        self._token = None
        self._token_until = 0.0

    # ── settings ──────────────────────────────────────────────────────────────
    def _settings(self) -> dict:
        return {
            "client_id": env("AMAZON_CREATORS_CLIENT_ID"),
            "client_secret": env("AMAZON_CREATORS_CLIENT_SECRET"),
            "partner_tag": env("AMAZON_PARTNER_TAG"),
            "token_url": env("AMAZON_CREATORS_TOKEN_URL", "https://api.amazon.co.uk/auth/o2/token"),
            "base": env("AMAZON_CREATORS_API_BASE", "https://creatorsapi.amazon").rstrip("/"),
            "marketplace": env("AMAZON_MARKETPLACE", "www.amazon.in"),
        }

    def missing(self) -> list:
        s = self._settings()
        names = {"client_id": "AMAZON_CREATORS_CLIENT_ID", "client_secret": "AMAZON_CREATORS_CLIENT_SECRET",
                 "partner_tag": "AMAZON_PARTNER_TAG"}
        return [n for k, n in names.items() if not s[k]]

    def configured(self) -> bool:
        return not self.missing()

    # ── HTTP ──────────────────────────────────────────────────────────────────
    def _access_token(self, s: dict) -> str:
        if self._token and time.time() < self._token_until:
            return self._token
        resp = self.http.post(s["token_url"], json={
            "grant_type": "client_credentials", "client_id": s["client_id"],
            "client_secret": s["client_secret"], "scope": "creatorsapi::default",
        }, headers={"Content-Type": "application/json"}, timeout=TIMEOUT)
        if resp.status_code == 429:
            raise RateLimited("Amazon token endpoint is rate limiting", _retry_after(resp))
        body = _json(resp)
        if resp.status_code != 200 or not body.get("access_token"):
            raise ProviderError(f"Amazon token request failed ({resp.status_code}): "
                                f"{body.get('error_description') or body.get('error') or 'no token'}")
        self._token = body["access_token"]
        self._token_until = time.time() + max(60, int(body.get("expires_in") or 3600) - 60)
        return self._token

    def _call(self, operation: str, payload: dict) -> dict:
        if not self.configured():
            raise ProviderNotConfigured("Amazon Creators API keys are not set")
        s = self._settings()
        payload = {**payload, "marketplace": s["marketplace"], "partnerTag": s["partner_tag"], "resources": RESOURCES}
        for attempt in (1, 2):
            resp = self.http.post(f"{s['base']}/catalog/v1/{operation}", json=payload, headers={
                "Authorization": f"Bearer {self._access_token(s)}",
                "Content-Type": "application/json", "x-marketplace": s["marketplace"],
            }, timeout=TIMEOUT)
            body = _json(resp)
            if resp.status_code == 401 and attempt == 1:
                self._token = None          # expired token: fetch a new one, once
                continue
            if resp.status_code == 429:
                raise RateLimited(body.get("message") or "Amazon is rate limiting",
                                  body.get("retryAfterSeconds") or _retry_after(resp))
            if resp.status_code != 200:
                raise ProviderError(f"Amazon {operation} failed ({resp.status_code}): "
                                    f"{body.get('type') or ''} {body.get('reason') or body.get('message') or ''}".strip())
            return body
        raise ProviderError("Amazon rejected the access token")

    # ── Provider ──────────────────────────────────────────────────────────────
    def search(self, store: str, query: str, limit: int = 10) -> list:
        body = self._call("searchItems", {"keywords": query, "itemCount": max(1, min(10, limit))})
        items = (body.get("searchResult") or {}).get("items") or []
        return [o for o in (parse_item(i) for i in items) if o]

    def lookup(self, store: str, store_id: str) -> Optional[Offer]:
        body = self._call("getItems", {"itemIds": [store_id], "itemIdType": "ASIN"})
        wrapper = body.get("itemsResult") or body.get("itemResults") or {}
        for item in wrapper.get("items") or []:
            offer = parse_item(item)
            if offer and (offer.store_id or "").upper() == store_id.upper():
                return offer
        return None


def _json(resp) -> dict:
    try:
        body = resp.json()
        return body if isinstance(body, dict) else {}
    except ValueError:
        return {}


def _retry_after(resp) -> Optional[float]:
    try:
        return float((getattr(resp, "headers", None) or {}).get("Retry-After"))
    except (TypeError, ValueError):
        return None


def _money(node) -> Optional[float]:
    try:
        amount = float(((node or {}).get("money") or {}).get("amount"))
        return amount if amount > 0 else None
    except (TypeError, ValueError):
        return None


def parse_item(item: dict) -> Optional[Offer]:
    """One Creators API item as an Offer. No featured offer means no price and out of stock."""
    if not isinstance(item, dict) or not item.get("asin"):
        return None
    title = (((item.get("itemInfo") or {}).get("title") or {}).get("displayValue") or "").strip()
    listings = ((item.get("offersV2") or {}).get("listings")) or []
    listing = next((li for li in listings if li.get("isBuyBoxWinner")), listings[0] if listings else None)
    price = original = None
    in_stock = False
    if listing:
        price = _money(listing.get("price"))
        original = _money((listing.get("price") or {}).get("savingBasis"))
        kind = str((listing.get("availability") or {}).get("type") or "").upper()
        in_stock = price is not None and kind not in ("OUT_OF_STOCK", "UNAVAILABLE")
    url = item.get("detailPageURL") or ""
    return Offer(
        store="amazon", store_id=item["asin"], title=title or item["asin"], price=price,
        original_price=original if original and price and original > price else None,
        url=url if store_of_url(url) == "amazon" else f"https://www.amazon.in/dp/{item['asin']}",
        image_url=(((item.get("images") or {}).get("primary") or {}).get("large") or {}).get("url"),
        in_stock=in_stock,
    )
