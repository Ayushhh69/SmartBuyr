"""The outbound store redirect and its allow-list, click records, "paste a link", and the extension's lookup."""
from urllib.parse import parse_qs, urlsplit

import pytest
from bson import ObjectId

import links
from support import offer, scenario

EVIL = [
    "https://evil.example/dp/B0ABCDE123",
    "https://amazon.in.evil.example/dp/B0ABCDE123",
    "https://evilamazon.in/dp/B0ABCDE123",
    "https://www.amazon.in@evil.example/dp/B0ABCDE123",
    "https://evil.example\\@www.amazon.in/dp/B0ABCDE123",
    "https://www.amazon.in:8443/dp/B0ABCDE123",
    "http://www.amazon.in/dp/B0ABCDE123",
    "//www.amazon.in/dp/B0ABCDE123",
    "/dp/B0ABCDE123",
    "javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "https://www.amazon.com/dp/B0ABCDE123",
    "https://www.flipkart.com.evil.example/x",
    "https://www.amazon.in/dp/B0ABCDE123\r\nSet-Cookie: x=1",
    "https://www.amazon.in /dp/B0ABCDE123",
    "ftp://www.amazon.in/x",
    "https:///www.amazon.in/x",
    "",
]
GOOD = [
    ("https://www.amazon.in/dp/B0ABCDE123", "amazon"),
    ("https://amazon.in/dp/B0ABCDE123?th=1", "amazon"),
    ("https://WWW.AMAZON.IN/dp/B0ABCDE123", "amazon"),
    ("https://www.amazon.in:443/dp/B0ABCDE123", "amazon"),
    ("https://www.flipkart.com/x/p/itm1?pid=TVSDD2DSPYU3BFZY", "flipkart"),
    ("https://dl.flipkart.com/dl/x/p/itm1?pid=TVSDD2DSPYU3BFZY", "flipkart"),
]


@pytest.mark.parametrize("url", EVIL)
def test_allow_list_refuses(url):
    assert links.store_of_url(url) is None


@pytest.mark.parametrize("url,store", GOOD)
def test_allow_list_accepts_store_links(url, store):
    assert links.store_of_url(url) == store


def test_affiliate_tag_is_set_once():
    out = links.with_affiliate_tag("https://www.amazon.in/dp/B0ABCDE123?th=1&tag=someone-else-21#frag", "amazon", "mine-21")
    q = parse_qs(urlsplit(out).query)
    assert q == {"th": ["1"], "tag": ["mine-21"]} and "#" not in out
    out = links.with_affiliate_tag("https://www.flipkart.com/x/p/itm1?pid=P&affid=old", "flipkart", "me")
    assert parse_qs(urlsplit(out).query) == {"pid": ["P"], "affid": ["me"]}
    assert links.with_affiliate_tag("https://www.amazon.in/dp/X", "amazon", "") == "https://www.amazon.in/dp/X"


@scenario
async def test_redirect_refuses_everything_off_the_allow_list(ctx):
    for url in EVIL:
        r = await ctx.http.get("/api/go", params={"u": url}, follow_redirects=False)
        assert r.status_code == 400, url
        assert "location" not in r.headers
    assert await ctx.db.clicks.count_documents({}) == 0
    assert (await ctx.http.get("/api/go", follow_redirects=False)).status_code == 400


@scenario
async def test_redirect_adds_the_tag_and_records_the_click(ctx):
    ctx.enable_email()
    ctx.monkeypatch.setenv("AFFILIATE_AMAZON_TAG", "smartbuyr-21")
    pid = await ctx.product(seller_prices=[
        {"seller_name": "Amazon", "price": 1000, "url": "https://www.amazon.in/dp/B0TEST0001?tag=old-21"},
        {"seller_name": "Flipkart", "price": 990, "url": "https://www.flipkart.com/x/p/itm1?pid=TVSDD2DSPYU3BFZY"},
        {"seller_name": "Croma", "price": 980, "url": "https://www.croma.com/x"}])

    r = await ctx.http.get(f"/api/go?pid={pid}&store=amazon", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://www.amazon.in/dp/B0TEST0001?tag=smartbuyr-21"
    assert r.headers["referrer-policy"] == "no-referrer"
    # Flipkart has no tag configured: the link goes out untouched
    r = await ctx.http.get(f"/api/go?pid={pid}&store=flipkart", follow_redirects=False)
    assert r.headers["location"] == "https://www.flipkart.com/x/p/itm1?pid=TVSDD2DSPYU3BFZY"
    # a seller that is not an allowed store is never a destination, even though the record holds its link
    assert (await ctx.http.get(f"/api/go?pid={pid}&store=croma", follow_redirects=False)).status_code == 404
    assert (await ctx.http.get("/api/go?pid=nonsense", follow_redirects=False)).status_code == 400
    assert (await ctx.http.get("/api/go?pid=507f1f77bcf86cd799439011", follow_redirects=False)).status_code == 404

    # a search result that has no record yet goes by its own link
    user = await ctx.sign_in("clicker@example.com")
    r = await ctx.http.get("/api/go", params={"u": "https://www.amazon.in/dp/B0OTHER001"}, follow_redirects=False)
    assert r.headers["location"] == "https://www.amazon.in/dp/B0OTHER001?tag=smartbuyr-21"

    clicks = await ctx.db.clicks.find({}).sort("at", 1).to_list(10)
    assert [(c["product_id"], c["store"], c["user_id"], c["affiliate"]) for c in clicks] == [
        (pid, "amazon", None, True), (pid, "flipkart", None, False), (None, "amazon", user["id"], True)]
    # product, store, time, and the account id when signed in: nothing else about the visitor
    assert all(set(c) == {"_id", "product_id", "store", "at", "user_id", "affiliate"} for c in clicks)

    # the owner's view
    ctx.monkeypatch.setenv("ADMIN_TOKEN", "admin-token")
    assert (await ctx.http.get("/api/admin/clicks")).status_code == 401
    view = (await ctx.http.get("/api/admin/clicks", headers={"X-Admin-Token": "admin-token"})).json()
    assert view["total"] == 3
    assert {s["store"]: (s["clicks"], s["with_affiliate_tag"]) for s in view["by_store"]} == {"amazon": (2, 2), "flipkart": (1, 0)}
    assert {(p["store"], p["clicks"], p["name"]) for p in view["by_product"]} == {("amazon", 1, "Test Phone"), ("flipkart", 1, "Test Phone")}


# ── paste a link ──────────────────────────────────────────────────────────────
@scenario
async def test_paste_a_link_resolves_through_the_provider_and_starts_tracking(ctx):
    fx = ctx.enable_fixture()
    fx.put(offer(store_id="B0PASTE001", title="Pasted Kettle", price=1299.0, original_price=1999.0))
    r = await ctx.http.post("/api/track", json={"url": "www.amazon.in/Pasted-Kettle/dp/B0PASTE001/ref=x?th=1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] is True and body["on_watchlist"] is False
    p = body["product"]
    assert (p["name"], p["current_price"], p["store"], p["store_id"], p["tracked"]) == ("Pasted Kettle", 1299.0, "amazon", "B0PASTE001", True)
    assert fx.calls == [("lookup", "amazon", "B0PASTE001")]
    assert await ctx.db.price_history.count_documents({"product_id": p["_id"]}) == 1

    # pasting it again does not fetch or duplicate
    again = await ctx.http.post("/api/track", json={"url": "https://www.amazon.in/dp/B0PASTE001"})
    assert again.json()["product"]["_id"] == p["_id"] and again.json()["created"] is False
    assert len(fx.calls) == 1 and await ctx.db.products.count_documents({}) == 1

    # signed in, it lands on the watchlist
    ctx.enable_email()
    await ctx.sign_in("paster@example.com")
    r = await ctx.http.post("/api/track", json={"url": "https://www.amazon.in/dp/B0PASTE001"})
    assert r.json()["on_watchlist"] is True
    assert [i["key"] for i in (await ctx.http.get("/api/me/items/saved")).json()["items"]] == [f"pid:{p['_id']}"]

    # the extension's lookup reads the record without touching a store
    fx.calls.clear()
    found = (await ctx.http.get("/api/track/lookup", params={"url": "https://www.amazon.in/gp/product/B0PASTE001"})).json()
    assert found["tracked"] is True and found["product"]["_id"] == p["_id"] and fx.calls == []
    missing = (await ctx.http.get("/api/track/lookup", params={"url": "https://www.amazon.in/dp/B0NOTYET01"})).json()
    assert missing == {"tracked": False, "store": "amazon", "store_id": "B0NOTYET01"}


@scenario
async def test_paste_a_link_failures_are_honest(ctx):
    fx = ctx.enable_fixture()
    post = lambda url: ctx.http.post("/api/track", json={"url": url})        # noqa: E731
    r = await post("https://www.myntra.com/shoes/1")
    assert r.status_code == 422 and "Only Amazon.in and Flipkart" in r.json()["detail"]
    assert (await post("https://amzn.in/d/abc")).status_code == 422
    r = await post("https://www.amazon.in/dp/B0UNKNOWN1")
    assert r.status_code == 404
    fx.fail["amazon"] = "error"
    r = await post("https://www.amazon.in/dp/B0UNKNOWN1")
    assert r.status_code == 502 and "not tracked yet" in r.json()["detail"]
    fx.fail["amazon"] = "rate"
    assert (await post("https://www.amazon.in/dp/B0UNKNOWN1")).status_code == 503
    fx.fail.clear()
    fx.put(offer(store_id="B0NOPRICE1", price=None, in_stock=False))
    assert (await post("https://www.amazon.in/dp/B0NOPRICE1")).status_code == 409
    assert await ctx.db.products.count_documents({}) == 0
    assert (await ctx.http.get("/api/track/lookup", params={"url": "https://example.com/x"})).status_code == 422


@scenario
async def test_paste_a_link_without_any_source(ctx):
    ctx.monkeypatch.setenv("SCRAPERS_ENABLED", "0")
    for var in ("AMAZON_CREATORS_CLIENT_ID", "PRICE_API_URL"):
        ctx.monkeypatch.delenv(var, raising=False)
    r = await ctx.http.post("/api/track", json={"url": "https://www.amazon.in/dp/B0ABCDE123"})
    assert r.status_code == 503 and "No price source is configured for Amazon" in r.json()["detail"]


@scenario
async def test_live_search_uses_the_fixture_and_never_the_scrapers(ctx):
    from routers import search

    def forbidden(*a, **k):
        raise AssertionError("a scraper was called while the fixture source is on")
    ctx.monkeypatch.setattr(search, "search_amazon", forbidden)
    ctx.monkeypatch.setattr(search, "search_flipkart", forbidden)
    fx = ctx.enable_fixture()
    fx.put(offer(store_id="B0SEARCH01", title="Fixture Headphones", price=2499.0))
    fx.put(offer(store="flipkart", store_id="ACCSEARCH0000001", title="Fixture Headphones FK", price=2399.0))
    body = (await ctx.http.get("/api/search/", params={"q": "headphones", "use_cache": "false"})).json()
    assert body["source_status"] == {"amazon": "ok", "flipkart": "ok"} and body["total"] == 2
    assert {r["store_id"] for r in body["results"]} == {"B0SEARCH01", "ACCSEARCH0000001"}
    sources = (await ctx.http.get("/api/sources")).json()["sources"]
    assert [(s["name"], s["configured"], s["last_result"]) for s in sources][0] == ("fixture", True, "ok")
    by_name = {s["name"]: s for s in sources}
    assert by_name["amazon_api"]["configured"] is False and by_name["amazon_api"]["missing"]
    assert by_name["fixture"]["in_use_for"] == ["amazon", "flipkart"] and "last_error" not in by_name["fixture"]
    await __import__("asyncio").sleep(0.05)                                   # let the background save finish
    p = await ctx.db.products.find_one({"store_id": "B0SEARCH01"})
    assert p and p["store"] == "amazon" and p["tracked"] is False


def test_object_id_helper():
    assert ObjectId.is_valid("507f1f77bcf86cd799439011")
