"""The existing scrapers behind the provider interface. How they talk to the stores is unchanged."""
from typing import Optional

from config import env_flag
from providers.base import Offer, Provider, offer_from_result


class ScraperProvider(Provider):
    kind = "scraper"
    min_interval = 10.0

    def __init__(self, store: str):
        self.stores = (store,)
        self.name = f"{store}_scraper"
        self.label = f"{'Amazon.in' if store == 'amazon' else 'Flipkart'} page scraper"

    def configured(self) -> bool:
        return env_flag("SCRAPERS_ENABLED", True)

    def missing(self) -> list:
        return [] if self.configured() else ["SCRAPERS_ENABLED"]

    def _raw(self, query: str, limit: int) -> list:
        if self.stores[0] == "amazon":
            from scrapers.amazon import search_amazon
            return search_amazon(query, limit) or []
        from scrapers.flipkart import search_flipkart
        return search_flipkart(query, limit) or []

    def search(self, store: str, query: str, limit: int = 10) -> list:
        return [offer_from_result(r) for r in self._raw(query, limit)]

    def lookup(self, store: str, store_id: str) -> Optional[Offer]:
        # The scrapers only know the search page, so a product is looked up by searching for its id.
        for offer in self.search(store, store_id, 5):
            if offer.store_id and offer.store_id.upper() == store_id.upper():
                return offer
        return None
