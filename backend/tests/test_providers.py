"""The provider interface, each adapter against recorded-shape fixtures, and the registry. No network."""
import asyncio
import json
import os
from datetime import datetime, timedelta

import pytest

import config
import links
from providers import (ProviderError, ProviderNotConfigured, RateLimited, Registry, backoff_seconds,
                       offer_from_result)
from providers.amazon_api import AmazonCreatorsProvider, parse_item
from providers.fixture import FixtureProvider
from providers.flipkart_api import FlipkartAffiliateProvider, parse_product
from providers.generic import GenericHTTPProvider
from providers.scraper import ScraperProvider
from support import FakeHTTP, FakeResponse, offer

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ("AMAZON_CREATORS_CLIENT_ID", "AMAZON_CREATORS_CLIENT_SECRET", "AMAZON_PARTNER_TAG",
                "FLIPKART_AFFILIATE_ID", "FLIPKART_AFFILIATE_TOKEN", "PRICE_API_URL", "PRICE_API_KEY",
                "PRICE_API_STORES", "SCRAPERS_ENABLED", "APP_ENV", "SMARTBUYR_FIXTURE_PROVIDER", "VERCEL", "VERCEL_ENV"):
        monkeypatch.delenv(var, raising=False)


# ── pasted links ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("url,store,store_id", [
    ("https://www.amazon.in/Some-Thing/dp/B0ABCDE123/ref=sr_1_1?keywords=x", "amazon", "B0ABCDE123"),
    ("amazon.in/dp/b0abcde123", "amazon", "B0ABCDE123"),
    ("http://www.amazon.in/gp/product/B0ABCDE123?th=1", "amazon", "B0ABCDE123"),
    ("https://www.flipkart.com/some-tv/p/itmabc123?pid=TVSDD2DSPYU3BFZY&lid=x", "flipkart", "TVSDD2DSPYU3BFZY"),
    ("https://dl.flipkart.com/dl/some-tv/p/itmabc123?pid=tvsdd2dspyu3bfzy", "flipkart", "TVSDD2DSPYU3BFZY"),
])
def test_parse_product_url(url, store, store_id):
    ref = links.parse_product_url(url)
    assert (ref["store"], ref["store_id"]) == (store, store_id)
    assert links.store_of_url(ref["url"]) == store      # the cleaned link is itself on the allow-list


@pytest.mark.parametrize("url", [
    "", "   ", "not a link", "https://www.amazon.com/dp/B0ABCDE123", "https://www.amazon.in/s?k=phone",
    "https://amzn.in/d/abc", "https://www.flipkart.com/search?q=tv", "https://www.flipkart.com/x/p/itm1?pid=short",
    "https://www.myntra.com/p/1", "https://amazon.in.evil.example/dp/B0ABCDE123", "javascript:alert(1)",
    "https://user@www.amazon.in/dp/B0ABCDE123",
])
def test_parse_product_url_rejects(url):
    with pytest.raises(ValueError):
        links.parse_product_url(url)


# ── Amazon Creators API adapter ───────────────────────────────────────────────
def amazon(monkeypatch, http):
    monkeypatch.setenv("AMAZON_CREATORS_CLIENT_ID", "cid")
    monkeypatch.setenv("AMAZON_CREATORS_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("AMAZON_PARTNER_TAG", "example-21")
    return AmazonCreatorsProvider(http=http)


TOKEN = FakeResponse(200, {"access_token": "Atc|tok", "token_type": "bearer", "expires_in": 3600})


def test_amazon_not_configured_without_keys():
    p = AmazonCreatorsProvider(http=FakeHTTP())
    assert not p.configured()
    assert p.missing() == ["AMAZON_CREATORS_CLIENT_ID", "AMAZON_CREATORS_CLIENT_SECRET", "AMAZON_PARTNER_TAG"]
    with pytest.raises(ProviderNotConfigured):
        p.lookup("amazon", "B09B2SBHQK")
    assert p.http.calls == []           # nothing was sent anywhere


def test_amazon_getitems_request_and_parse(monkeypatch):
    http = FakeHTTP().on("/auth/o2/token", TOKEN).on("/catalog/v1/getItems", FakeResponse(200, load("amazon_creators_getitems.json")))
    p = amazon(monkeypatch, http)
    o = p.lookup("amazon", "B09B2SBHQK")
    token_call, items_call = http.calls
    assert token_call["url"] == "https://api.amazon.co.uk/auth/o2/token"
    assert token_call["json"] == {"grant_type": "client_credentials", "client_id": "cid",
                                  "client_secret": "csecret", "scope": "creatorsapi::default"}
    assert items_call["url"] == "https://creatorsapi.amazon/catalog/v1/getItems"
    assert items_call["headers"]["Authorization"] == "Bearer Atc|tok"
    assert items_call["headers"]["x-marketplace"] == "www.amazon.in"
    body = items_call["json"]
    assert body["itemIds"] == ["B09B2SBHQK"] and body["itemIdType"] == "ASIN"
    assert body["partnerTag"] == "example-21" and body["marketplace"] == "www.amazon.in"
    assert "offersV2.listings.price" in body["resources"]
    # the buy-box listing wins, not the first one
    assert (o.store, o.store_id, o.price, o.original_price, o.in_stock) == ("amazon", "B09B2SBHQK", 24999.0, 32999.0, True)
    assert o.title == "Example Wireless Headphones (Black)" and o.url.startswith("https://www.amazon.in/dp/B09B2SBHQK")
    assert o.image_url.endswith(".jpg")
    # the token is reused
    p.lookup("amazon", "B09B2SBHQK")
    assert sum("/token" in c["url"] for c in http.calls) == 1


def test_amazon_accepts_both_documented_wrapper_keys(monkeypatch):
    body = load("amazon_creators_getitems.json")
    alt = {"itemResults": body["itemsResult"]}
    http = FakeHTTP().on("/token", TOKEN).on("/getItems", FakeResponse(200, alt))
    assert amazon(monkeypatch, http).lookup("amazon", "B09B2SBHQK").price == 24999.0


def test_amazon_search_and_item_without_offer(monkeypatch):
    http = FakeHTTP().on("/token", TOKEN).on("/searchItems", FakeResponse(200, load("amazon_creators_search.json")))
    found = amazon(monkeypatch, http).search("amazon", "headphones", 50)
    assert http.calls[1]["json"]["keywords"] == "headphones" and http.calls[1]["json"]["itemCount"] == 10
    assert [o.store_id for o in found] == ["B09B2SBHQK", "B0NOOFFER01"]
    assert found[1].price is None and found[1].in_stock is False      # no featured offer = no price, out of stock


def test_amazon_unknown_item_is_none(monkeypatch):
    http = FakeHTTP().on("/token", TOKEN).on("/getItems", FakeResponse(200, {"errors": [{"code": "ItemNotAccessible", "message": "x"}]}))
    assert amazon(monkeypatch, http).lookup("amazon", "B000000000") is None


def test_amazon_errors(monkeypatch):
    throttled = FakeResponse(429, {"type": "ThrottleException", "message": "slow down", "retryAfterSeconds": 7})
    p = amazon(monkeypatch, FakeHTTP().on("/token", TOKEN).on("/getItems", throttled))
    with pytest.raises(RateLimited) as e:
        p.lookup("amazon", "B09B2SBHQK")
    assert e.value.retry_after == 7
    denied = FakeResponse(403, {"type": "AccessDeniedException", "reason": "AssociateNotEligible"})
    with pytest.raises(ProviderError, match="AssociateNotEligible"):
        amazon(monkeypatch, FakeHTTP().on("/token", TOKEN).on("/getItems", denied)).lookup("amazon", "B09B2SBHQK")
    bad_token = FakeResponse(400, {"error": "invalid_client", "error_description": "bad secret"})
    with pytest.raises(ProviderError, match="bad secret"):
        amazon(monkeypatch, FakeHTTP().on("/token", bad_token)).lookup("amazon", "B09B2SBHQK")


def test_amazon_refreshes_an_expired_token_once(monkeypatch):
    answers = iter([FakeResponse(401, {"type": "UnauthorizedException", "reason": "TokenExpired"}),
                    FakeResponse(200, load("amazon_creators_getitems.json"))])
    http = FakeHTTP().on("/token", TOKEN).on("/getItems", lambda call: next(answers))
    assert amazon(monkeypatch, http).lookup("amazon", "B09B2SBHQK").price == 24999.0
    assert sum("/token" in c["url"] for c in http.calls) == 2


def test_amazon_parse_item_ignores_a_foreign_link():
    item = {"asin": "B09B2SBHQK", "detailPageURL": "https://evil.example/x"}
    assert parse_item(item).url == "https://www.amazon.in/dp/B09B2SBHQK"
    assert parse_item({}) is None and parse_item({"itemInfo": {}}) is None


# ── Flipkart Affiliate API adapter ────────────────────────────────────────────
def flipkart(monkeypatch, http):
    monkeypatch.setenv("FLIPKART_AFFILIATE_ID", "exampleid")
    monkeypatch.setenv("FLIPKART_AFFILIATE_TOKEN", "tok")
    return FlipkartAffiliateProvider(http=http)


def test_flipkart_not_configured_without_keys():
    p = FlipkartAffiliateProvider(http=FakeHTTP())
    assert not p.configured() and p.missing() == ["FLIPKART_AFFILIATE_ID", "FLIPKART_AFFILIATE_TOKEN"]
    with pytest.raises(ProviderNotConfigured):
        p.search("flipkart", "tv")
    assert p.http.calls == []


def test_flipkart_search_request_and_parse(monkeypatch):
    http = FakeHTTP().on("/search.json", FakeResponse(200, load("flipkart_search.json")))
    found = flipkart(monkeypatch, http).search("flipkart", "sony tv", 25)
    call = http.calls[0]
    assert call["url"] == "https://affiliate-api.flipkart.net/affiliate/1.0/search.json"
    assert call["params"] == {"query": "sony tv", "resultCount": 10}
    assert call["headers"]["Fk-Affiliate-Id"] == "exampleid" and call["headers"]["Fk-Affiliate-Token"] == "tok"
    tv, phone = found
    # the special price is what is charged; MRP is the struck-through price
    assert (tv.store_id, tv.price, tv.original_price, tv.in_stock) == ("TVSDD2DSPYU3BFZY", 23999.0, 31990.0, True)
    assert tv.image_url.endswith("400/400/example.jpeg") and links.store_of_url(tv.url) == "flipkart"
    assert (phone.price, phone.in_stock, phone.image_url) == (8999.0, False, None)


def test_flipkart_product_lookup(monkeypatch):
    http = FakeHTTP().on("/product.json", FakeResponse(200, load("flipkart_product.json")))
    o = flipkart(monkeypatch, http).lookup("flipkart", "TVSDD2DSPYU3BFZY")
    assert http.calls[0]["params"] == {"id": "TVSDD2DSPYU3BFZY"}
    assert o.price == 23999.0 and o.title.startswith("Example 43 inch")


def test_flipkart_errors(monkeypatch):
    assert flipkart(monkeypatch, FakeHTTP().on("/product.json", FakeResponse(404))).lookup("flipkart", "X" * 16) is None
    with pytest.raises(ProviderError, match="401"):
        flipkart(monkeypatch, FakeHTTP().on("/search.json", FakeResponse(401, {}))).search("flipkart", "tv")
    with pytest.raises(RateLimited):
        flipkart(monkeypatch, FakeHTTP().on("/search.json", FakeResponse(429, {}))).search("flipkart", "tv")
    with pytest.raises(ProviderError, match="not JSON"):
        flipkart(monkeypatch, FakeHTTP().on("/search.json", FakeResponse(200, None))).search("flipkart", "tv")
    assert parse_product({"productBaseInfoV1": {"title": "no id"}}) is None


# ── generic price-data provider ───────────────────────────────────────────────
def test_generic_provider(monkeypatch):
    data = load("price_api.json")
    http = FakeHTTP().on("/v1/search", FakeResponse(200, data["search"])).on("/v1/product", FakeResponse(200, data["product"]))
    p = GenericHTTPProvider(http=http)
    assert not p.configured() and p.missing() == ["PRICE_API_URL"]
    with pytest.raises(ProviderNotConfigured):
        p.search("amazon", "kettle")
    monkeypatch.setenv("PRICE_API_URL", "https://prices.example.com/v1/")
    monkeypatch.setenv("PRICE_API_KEY", "k")
    assert p.configured() and p.stores == ("amazon", "flipkart")
    found = p.search("amazon", "kettle", 5)
    call = http.calls[0]
    assert call["url"] == "https://prices.example.com/v1/search"
    assert call["params"] == {"store": "amazon", "q": "kettle", "limit": 5}
    assert call["headers"]["Authorization"] == "Bearer k"
    assert [o.store_id for o in found] == ["B0GENERIC01", "B0GENERIC02"]       # the item without an id is dropped
    assert (found[0].price, found[0].original_price, found[0].rating, found[0].review_count) == (1299.0, 1999.0, 4.2, 311)
    assert found[1].url == ""                                                   # a link off the store is not kept
    assert p.lookup("amazon", "B0GENERIC01").price == 1249.5
    monkeypatch.setenv("PRICE_API_STORES", "flipkart, nonsense")
    assert p.stores == ("flipkart",)


def test_generic_provider_errors(monkeypatch):
    monkeypatch.setenv("PRICE_API_URL", "https://prices.example.com/v1")
    assert GenericHTTPProvider(http=FakeHTTP().on("/product", FakeResponse(404))).lookup("amazon", "X") is None
    with pytest.raises(RateLimited) as e:
        GenericHTTPProvider(http=FakeHTTP().on("/search", FakeResponse(429, {}, {"Retry-After": "12"}))).search("amazon", "x")
    assert e.value.retry_after == 12
    with pytest.raises(ProviderError):
        GenericHTTPProvider(http=FakeHTTP().on("/search", FakeResponse(500, {}))).search("amazon", "x")


# ── scraper provider (the scraper functions are replaced: no network) ─────────
def test_scraper_provider_wraps_the_scrapers(monkeypatch):
    from scrapers import amazon as amazon_scraper, flipkart as flipkart_scraper
    seen = []
    monkeypatch.setattr(amazon_scraper, "search_amazon", lambda q, n: seen.append(("a", q, n)) or [
        {"title": "Phone", "price": 100.0, "source": "amazon", "asin": "B0ABCDE123", "product_url": "https://www.amazon.in/dp/B0ABCDE123", "prime": True}])
    monkeypatch.setattr(flipkart_scraper, "search_flipkart", lambda q, n: seen.append(("f", q, n)) or [
        {"title": "TV", "price": 200.0, "source": "flipkart", "product_url": "https://www.flipkart.com/tv/p/itm1?pid=TVSDD2DSPYU3BFZY"}])
    a, f = ScraperProvider("amazon"), ScraperProvider("flipkart")
    assert a.configured() and a.kind == "scraper"
    assert a.lookup("amazon", "b0abcde123").price == 100.0
    assert a.lookup("amazon", "B0OTHER0000") is None
    assert f.lookup("flipkart", "TVSDD2DSPYU3BFZY").store_id == "TVSDD2DSPYU3BFZY"      # the pid is read from the link
    assert seen[0] == ("a", "b0abcde123", 5)
    assert a.search("amazon", "phone", 3)[0].to_result()["prime"] is True
    monkeypatch.setenv("SCRAPERS_ENABLED", "0")
    assert not a.configured() and a.missing() == ["SCRAPERS_ENABLED"]


def test_offer_round_trip():
    o = offer(price=750.0, original_price=1000.0)
    r = o.to_result()
    assert r["discount_pct"] == 25 and r["source"] == "amazon" and r["product_url"] == o.url
    assert offer_from_result(r).store_id == "B0TEST0001"


# ── registry ──────────────────────────────────────────────────────────────────
def test_registry_prefers_api_then_generic_then_scraper(monkeypatch):
    reg = Registry()
    assert [p.name for p in reg.for_store("amazon")] == ["amazon_scraper"]
    assert reg.uses_scraper("amazon")
    monkeypatch.setenv("PRICE_API_URL", "https://prices.example.com")
    assert [p.name for p in reg.for_store("flipkart")] == ["price_api", "flipkart_scraper"]
    monkeypatch.setenv("FLIPKART_AFFILIATE_ID", "i")
    monkeypatch.setenv("FLIPKART_AFFILIATE_TOKEN", "t")
    assert [p.name for p in reg.for_store("flipkart")] == ["flipkart_api", "price_api", "flipkart_scraper"]
    monkeypatch.setenv("SCRAPERS_ENABLED", "false")
    monkeypatch.delenv("PRICE_API_URL")
    assert reg.for_store("amazon") == []
    with pytest.raises(ProviderNotConfigured):
        asyncio.run(reg.lookup("amazon", "B0ABCDE123"))


def test_registry_reports_configured_and_last_fetch(monkeypatch):
    class Flaky(FixtureProvider):
        name, kind, stores = "flaky", "api", ("amazon",)

        def configured(self):
            return True

        def lookup(self, store, store_id):
            if store_id == "BAD":
                raise ProviderError("boom")
            if store_id == "SLOW":
                raise RateLimited("slow", 500)
            return offer() if store_id == "OK" else None

    reg = Registry(providers=[Flaky(), AmazonCreatorsProvider(http=FakeHTTP())])
    described = {d["name"]: d for d in reg.describe()}
    assert described["flaky"]["configured"] and described["flaky"]["last_result"] is None
    assert described["amazon_api"]["configured"] is False
    assert described["amazon_api"]["missing"][0] == "AMAZON_CREATORS_CLIENT_ID"
    assert described["flaky"]["in_use_for"] == ["amazon"] and described["amazon_api"]["in_use_for"] == []

    assert asyncio.run(reg.lookup("amazon", "OK")).price == 1000.0
    assert reg.describe()[0]["last_result"] == "ok" and reg.describe()[0]["last_ok_at"] is not None
    assert asyncio.run(reg.lookup("amazon", "NONE")) is None
    assert reg.describe()[0]["last_result"] == "empty"
    with pytest.raises(ProviderError):
        asyncio.run(reg.lookup("amazon", "BAD"))
    d = reg.describe()[0]
    assert d["last_result"] == "failed" and "boom" in d["last_error"] and d["consecutive_failures"] == 1
    assert reg.backing_off(reg._real[0])
    with pytest.raises(RateLimited):
        asyncio.run(reg.lookup("amazon", "SLOW"))
    d = reg.describe()[0]
    assert d["last_result"] == "rate_limited" and d["consecutive_failures"] == 2
    assert d["backoff_until"] >= datetime.utcnow() + timedelta(seconds=490)      # the source's Retry-After is honoured
    asyncio.run(reg.lookup("amazon", "OK"))
    assert reg.describe()[0]["consecutive_failures"] == 0 and not reg.backing_off(reg._real[0])


def test_backoff_grows_and_is_capped():
    assert [backoff_seconds(n, 60, 3600) for n in range(0, 9)] == [0, 60, 120, 240, 480, 960, 1920, 3600, 3600]


def test_registry_spaces_calls_to_one_source():
    class Slow(FixtureProvider):
        name, kind, stores, min_interval = "slow", "api", ("amazon",), 0.15

        def configured(self):
            return True

        def lookup(self, store, store_id):
            return offer()

    reg = Registry(providers=[Slow()])

    async def three():
        loop = asyncio.get_event_loop()
        t0 = loop.time()
        for _ in range(3):
            await reg.lookup("amazon", "X", throttle=True)
        return loop.time() - t0
    assert asyncio.run(three()) >= 0.28       # two gaps of 0.15s between three calls


# ── the fixture source cannot be turned on in production ──────────────────────
@pytest.mark.parametrize("env,expected", [
    ({"APP_ENV": "test", "SMARTBUYR_FIXTURE_PROVIDER": "1"}, True),
    ({"SMARTBUYR_FIXTURE_PROVIDER": "1"}, False),
    ({"APP_ENV": "test"}, False),
    ({"APP_ENV": "production", "SMARTBUYR_FIXTURE_PROVIDER": "1"}, False),
    ({"APP_ENV": "test", "SMARTBUYR_FIXTURE_PROVIDER": "1", "VERCEL": "1"}, False),
    ({"APP_ENV": "test", "SMARTBUYR_FIXTURE_PROVIDER": "1", "VERCEL_ENV": "production"}, False),
    ({"APP_ENV": "test", "SMARTBUYR_FIXTURE_PROVIDER": "true"}, False),
])
def test_fixture_flag(monkeypatch, env, expected):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert config.fixture_enabled() is expected
    reg = Registry()
    reg.fixture.put(offer())
    assert (reg.for_store("amazon")[0].kind == "fixture") is expected
    assert ("fixture" in [d["name"] for d in reg.describe()]) is expected
    if expected:
        # when it is on, it is the only source: a test run cannot reach a store
        assert [p.name for p in reg.for_store("amazon")] == ["fixture"] == [p.name for p in reg.for_store("flipkart")]
        assert reg.fixture.lookup("amazon", "B0TEST0001").price == 1000.0
    else:
        with pytest.raises(ProviderError, match="disabled"):
            reg.fixture.lookup("amazon", "B0TEST0001")


def test_test_routes_are_not_mounted_by_default():
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    assert client.post("/api/test/tracker/run").status_code == 404
    assert client.post("/api/test/fixture/price", json={"store": "amazon", "store_id": "x", "price": 1}).status_code == 404
    assert not any(getattr(r, "path", "").startswith("/api/test") for r in app.routes)
