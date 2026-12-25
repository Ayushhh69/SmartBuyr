"""
The price source interface. Everything that fetches a price (the scrapers, the
store APIs, a generic price-data service, the test fixture) is a Provider, and
the rest of the app only sees Offers.
"""
from dataclasses import dataclass, field
from typing import Optional

STORES = ("amazon", "flipkart")
STORE_NAMES = {"amazon": "Amazon", "flipkart": "Flipkart"}


class ProviderError(Exception):
    """The source answered with an error, or its answer could not be read."""


class ProviderNotConfigured(ProviderError):
    """The source's environment keys are not set."""


class RateLimited(ProviderError):
    """The source asked us to slow down."""

    def __init__(self, message: str = "rate limited", retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class Offer:
    store: str                      # amazon | flipkart
    title: str
    price: Optional[float]          # rupees; None when the store shows no price
    store_id: Optional[str] = None  # ASIN, or Flipkart product id
    url: str = ""
    original_price: Optional[float] = None
    image_url: Optional[str] = None
    in_stock: bool = True
    rating: Optional[float] = None
    review_count: Optional[int] = None
    extra: dict = field(default_factory=dict)

    def to_result(self) -> dict:
        """The shape the live search has always returned for one result."""
        discount = None
        if self.price and self.original_price and self.original_price > self.price:
            discount = round((self.original_price - self.price) / self.original_price * 100)
        out = {
            "title": self.title, "price": self.price, "original_price": self.original_price,
            "discount_pct": discount, "rating": self.rating, "review_count": self.review_count,
            "image_url": self.image_url, "product_url": self.url, "in_stock": self.in_stock,
            "source": self.store, "store_id": self.store_id,
        }
        out.update(self.extra)
        return out


def offer_from_result(r: dict) -> Offer:
    """A search-result dict (from a scraper or from Offer.to_result) as an Offer."""
    store = r.get("source") or ""
    store_id = r.get("store_id") or r.get("asin")
    if not store_id and store == "flipkart":
        from links import flipkart_pid
        store_id = flipkart_pid(r.get("product_url") or "")
    extra = {k: r[k] for k in ("prime", "assured", "sponsored") if k in r}
    return Offer(store=store, title=r.get("title") or "", price=r.get("price"), store_id=store_id,
                 url=r.get("product_url") or "", original_price=r.get("original_price"),
                 image_url=r.get("image_url"), in_stock=r.get("in_stock", True),
                 rating=r.get("rating"), review_count=r.get("review_count"), extra=extra)


class Provider:
    """
    One source of prices. Methods block (they use `requests`); the registry
    runs them in a thread.
    """
    name = "provider"       # unique key, shown on the status view
    label = "Provider"
    kind = "api"            # scraper | api | generic | fixture
    stores: tuple = ()      # which stores it can answer for
    min_interval = 1.0      # seconds between two calls, for the tracker

    def configured(self) -> bool:
        return False

    def missing(self) -> list:
        """Names of the environment variables that are still unset."""
        return []

    def search(self, store: str, query: str, limit: int = 10) -> list:
        raise NotImplementedError

    def lookup(self, store: str, store_id: str) -> Optional[Offer]:
        """One product by its store id, or None when the store does not know it."""
        raise NotImplementedError
