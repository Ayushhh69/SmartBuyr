"""Home page queries, deals, exports, health, config, the admin and cron endpoints, rate limiting."""
from datetime import datetime
from xml.etree import ElementTree

from bson import ObjectId

import stats
from support import offer, scenario

NOW = datetime.utcnow()


# ── home page ─────────────────────────────────────────────────────────────────
@scenario
async def test_home_on_an_empty_database_has_no_figures_to_show(ctx):
    r = await ctx.http.get("/api/home")
    assert r.status_code == 200
    assert r.json() == {"counts": {"products_tracked": 0, "products_recorded": 0, "prices_recorded": 0,
                                   "alerts_watching": 0, "alert_emails_sent": 0},
                        "most_tracked": [], "biggest_drops": []}


@scenario
async def test_home_counts_are_computed_from_the_database(ctx):
    a = await ctx.product(name="A", store_id="B0AAAAAAA1")
    b = await ctx.product(name="B", store_id="B0BBBBBBB1")
    await ctx.product(name="C", store_id="B0CCCCCCC1", tracked=False)
    await ctx.history(a, [(3, 100), (2, 90), (1, 80)])
    await ctx.history(b, [(1, 50)])
    await ctx.db.alerts.insert_many([
        {"user_id": "u1", "product_id": a, "triggered": False},
        {"user_id": "u2", "product_id": a, "triggered": True, "notified": True},
        {"user_id": "u3", "product_id": b, "triggered": True, "notified": False},
    ])
    counts = (await ctx.http.get("/api/home")).json()["counts"]
    assert counts == {"products_tracked": 2, "products_recorded": 3, "prices_recorded": 4,
                      "alerts_watching": 1, "alert_emails_sent": 1}
    assert counts == await stats.counts(ctx.db)


@scenario
async def test_most_tracked_ranks_by_accounts_watching(ctx):
    a = await ctx.product(name="A", store_id="B0AAAAAAA1")
    b = await ctx.product(name="B", store_id="B0BBBBBBB1")
    c = await ctx.product(name="C", store_id="B0CCCCCCC1")
    await ctx.product(name="Nobody watches", store_id="B0DDDDDDD1")
    saved = lambda u, p: {"user_id": u, "kind": "saved", "key": f"pid:{p}", "product_id": p, "at": NOW}    # noqa: E731
    await ctx.db.user_items.insert_many([saved("u1", b), saved("u2", b), saved("u3", b), saved("u1", a),
                                         {"user_id": "u1", "kind": "recent", "key": f"pid:{c}", "product_id": c, "at": NOW},
                                         {"user_id": "u9", "kind": "saved", "key": "url:x", "product_id": None, "at": NOW}])
    await ctx.db.alerts.insert_many([{"user_id": "u1", "product_id": a}, {"user_id": "u1", "product_id": a},   # one account, two alerts: one vote
                                     {"user_id": "u2", "product_id": c},
                                     {"user_id": "u2", "product_id": "507f1f77bcf86cd799439011"}])           # product deleted
    top = await stats.most_tracked(ctx.db, 8)
    assert [(p["name"], p["watchers"]) for p in top] == [("B", 3), ("A", 2), ("C", 1)]
    assert set(top[0]) >= {"_id", "name", "current_price", "image_url", "watchers"}
    assert len(await stats.most_tracked(ctx.db, 2)) == 2
    assert [p["name"] for p in (await ctx.http.get("/api/home")).json()["most_tracked"]] == ["B", "A", "C"]


@scenario
async def test_biggest_drops_come_from_recorded_history(ctx):
    big = await ctx.product(name="Big drop", store_id="B0AAAAAAA1", current_price=600.0)
    small = await ctx.product(name="Small drop", store_id="B0BBBBBBB1", current_price=950.0)
    rose = await ctx.product(name="Rose", store_id="B0CCCCCCC1", current_price=1200.0)
    single = await ctx.product(name="One price", store_id="B0DDDDDDD1", current_price=10.0)
    old = await ctx.product(name="Old drop", store_id="B0EEEEEEE1", current_price=100.0)
    bounced = await ctx.product(name="Bounced back", store_id="B0FFFFFFF1", current_price=1000.0)
    two_stores = await ctx.product(name="Two stores", store_id="B0GGGGGGG1", current_price=900.0)
    await ctx.history(big, [(20, 1000), (10, 800), (1, 600)])
    await ctx.history(small, [(20, 1000), (1, 950)])
    await ctx.history(rose, [(20, 1000), (1, 1200)])
    await ctx.history(single, [(1, 10)])
    await ctx.history(old, [(80, 500), (60, 100)])                           # outside the 30-day window
    await ctx.history(bounced, [(20, 1000), (10, 500)])                      # history says 500, the record says 1000 again
    # a dearer store next to a cheaper one is not a drop
    await ctx.history(two_stores, [(5, 1000), (1, 1000)], seller="amazon")
    await ctx.history(two_stores, [(5, 900), (1, 900)], seller="flipkart")

    drops = await stats.biggest_drops(ctx.db, 30, 8)
    assert [(d["name"], d["drop_pct"], d["was_price"]) for d in drops] == [("Big drop", 40.0, 1000), ("Small drop", 5.0, 1000)]
    assert drops[0]["current_price"] == 600.0 and drops[0]["window_days"] == 30 and drops[0]["points"] == 3
    assert [d["name"] for d in await stats.biggest_drops(ctx.db, 90, 8)] == ["Old drop", "Big drop", "Small drop"]
    assert [d["name"] for d in (await ctx.http.get("/api/home")).json()["biggest_drops"]] == ["Big drop", "Small drop"]


# ── deals feed, RSS, CSV ──────────────────────────────────────────────────────
@scenario
async def test_deals_feed_scores_only_with_enough_history(ctx):
    ctx.monkeypatch.setenv("APP_URL", "https://smartbuyr.example")
    rich = await ctx.product(name="Rich <history> & more", store_id="B0AAAAAAA1", current_price=800.0)
    thin = await ctx.product(name="Thin history", store_id="B0BBBBBBB1", current_price=500.0)
    await ctx.history(rich, [(25, 1000), (20, 1200), (15, 1100), (10, 900), (5, 950), (0.01, 800)])
    await ctx.history(thin, [(2, 1000), (0.01, 500)])
    body = (await ctx.http.get("/api/deals")).json()
    assert "rule of thumb" in body["score_note"]
    by_name = {d["name"]: d for d in body["deals"]}
    assert [d["name"] for d in body["deals"]] == ["Thin history", "Rich <history> & more"]      # 50% then 33.3%
    assert by_name["Rich <history> & more"]["deal_score"] == 100                                 # at its recorded low
    assert by_name["Rich <history> & more"]["verdict"]["heuristic"] is True
    assert by_name["Thin history"]["deal_score"] is None and by_name["Thin history"]["verdict"] is None
    assert (await ctx.http.get("/api/deals?days=3")).status_code == 422

    r = await ctx.http.get("/api/deals.rss")
    assert r.headers["content-type"].startswith("application/rss+xml")
    root = ElementTree.fromstring(r.text)                                    # well-formed, with the awkward title escaped
    items = root.findall("./channel/item")
    assert len(items) == 2 and "Rich <history> & more" in items[1].findtext("title")
    assert items[1].findtext("link") == f"https://smartbuyr.example/?view=product&pid={rich}"


@scenario
async def test_guidance_and_csv_endpoints(ctx):
    pid = await ctx.product(current_price=800.0)
    g = (await ctx.http.get(f"/api/price-history/{pid}/guidance")).json()
    assert g["enough"] is False and g["reason"] == "No prices recorded yet."
    await ctx.history(pid, [(25, 1000), (20, 1200), (15, 1100), (10, 900), (5, 950), (0.01, 800)])
    g = (await ctx.http.get(f"/api/price-history/{pid}/guidance")).json()
    assert g["enough"] is True and g["current"] == 800 and g["range_30"]["low"] == 800 and g["range_30"]["high"] == 1200
    assert g["is_lowest_recorded"] is True and g["verdict"]["kind"] == "low"

    r = await ctx.http.get(f"/api/price-history/{pid}/export.csv")
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    rows = r.text.strip().splitlines()
    assert rows[0] == "recorded_at_utc,store,price_inr,in_stock" and len(rows) == 7
    assert rows[1].endswith(",Amazon,1000,") and rows[-1].split(",")[2] == "800"


# ── health, config ────────────────────────────────────────────────────────────
@scenario
async def test_health_and_config(ctx):
    h = (await ctx.http.get("/api/health")).json()
    assert h["status"] == "ok" and h["database"] is True
    c = (await ctx.http.get("/api/config")).json()
    assert c["database"] is True and c["email"] is False and c["fixture_data"] is False
    assert c["affiliate"] == {"amazon": False, "flipkart": False}
    assert c["sign_in"] == {"email": False, "google": False}
    ctx.monkeypatch.setenv("AFFILIATE_FLIPKART_ID", "me")
    ctx.enable_email()
    c = (await ctx.http.get("/api/config")).json()
    assert c["affiliate"] == {"amazon": False, "flipkart": True} and c["sign_in"]["email"] is True
    names = {s["name"]: s for s in c["sources"]}
    assert names["amazon_scraper"]["configured"] is True and names["amazon_api"]["configured"] is False
    assert "last_error" not in names["amazon_api"] and "missing" not in names["amazon_api"]     # nothing internal is public


def test_health_without_a_database(client, no_db):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "degraded" and r.json()["database"] is False
    assert client.get("/api/config").json()["database"] is False
    assert client.get("/api/home").status_code == 503
    assert client.get("/api/auth/me").json() == {"user": None, "email_sign_in": False, "google_sign_in": False}
    assert client.get("/api/go?u=https://www.amazon.in/dp/B0ABCDE123", follow_redirects=False).status_code == 503


def test_every_response_carries_a_request_id(client, no_db):
    r = client.get("/", headers={"X-Request-ID": "abc-123"})
    assert r.headers["x-request-id"] == "abc-123" and r.headers["x-content-type-options"] == "nosniff"
    assert len(client.get("/").headers["x-request-id"]) == 16


def test_structured_log_lines_are_json():
    import json
    import logging
    from logging_setup import JsonFormatter
    record = logging.LogRecord("smartbuyr.access", logging.INFO, __file__, 1, "request", (), None)
    record.status, record.path = 200, "/api/home"
    line = json.loads(JsonFormatter().format(record))
    assert line["level"] == "INFO" and line["message"] == "request" and line["status"] == 200 and line["path"] == "/api/home"
    assert line["time"].endswith("+00:00")


# ── admin status and cron ─────────────────────────────────────────────────────
@scenario
async def test_admin_status_shows_sources_and_tracker_runs(ctx):
    import tracker
    assert (await ctx.http.get("/api/admin/status")).status_code == 503       # disabled without ADMIN_TOKEN
    ctx.monkeypatch.setenv("ADMIN_TOKEN", "admin-token")
    assert (await ctx.http.get("/api/admin/status")).status_code == 401
    assert (await ctx.http.get("/api/admin/status", headers={"X-Admin-Token": "nope"})).status_code == 401
    fx = ctx.enable_fixture()
    fx.put(offer(price=900.0))
    await ctx.product()
    await ctx.product(store_id="B0MISSING1")
    await tracker.run_once(ctx.db, ctx.registry, trigger="test")
    body = (await ctx.http.get("/api/admin/status", headers={"X-Admin-Token": "admin-token"})).json()
    assert body["tracker"]["last_run"]["status"] == "partial"
    assert (body["tracker"]["last_run"]["checked"], body["tracker"]["last_run"]["failed"]) == (2, 1)
    assert body["tracker"]["tracked_products"] == 2 and body["tracker"]["next_product_due_at"]
    assert [f["fail_count"] for f in body["tracker"]["failing_products"]] == [1]
    fixture = next(s for s in body["sources"] if s["name"] == "fixture")
    assert fixture["configured"] and fixture["last_result"] in ("ok", "empty")
    assert "CRON_SECRET is not set" in body["schedule"]["cron_endpoint"]
    assert body["counts"]["prices_recorded"] == 1


@scenario
async def test_cron_endpoint_needs_its_secret_and_runs_the_tracker(ctx):
    assert (await ctx.http.get("/api/cron/track")).status_code == 503         # disabled without CRON_SECRET
    ctx.monkeypatch.setenv("CRON_SECRET", "cron-secret")
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "cron-secret"}, {"Authorization": "Bearer "}):
        assert (await ctx.http.get("/api/cron/track", headers=headers)).status_code == 401
    assert await ctx.db.tracker_runs.count_documents({}) == 0
    fx = ctx.enable_fixture()
    fx.put(offer(price=900.0))
    pid = await ctx.product()
    r = await ctx.http.get("/api/cron/track", headers={"Authorization": "Bearer cron-secret"})   # what Vercel Cron sends
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["trigger"], r.json()["checked"], r.json()["updated"]) == ("ok", "cron", 1, 1)
    assert (await ctx.db.products.find_one({"_id": ObjectId(pid)}))["current_price"] == 900.0


@scenario
async def test_catalogue_writes_are_owner_only(ctx):
    pid = await ctx.product()
    product = {"name": "n", "description": "d", "category": "c", "brand": "b", "current_price": 5}
    price = {"product_id": pid, "seller_id": "s", "seller_name": "S", "price": 1}
    calls = [("post", "/api/products/", product), ("put", f"/api/products/{pid}", {"name": "x"}),
             ("delete", f"/api/products/{pid}", None), ("post", "/api/price-history/", price),
             ("post", "/api/sellers/?name=x", None), ("delete", f"/api/reviews/{pid}", None)]
    for method, path, body in calls:
        assert (await ctx.http.request(method, path, json=body)).status_code == 503, path     # no ADMIN_TOKEN: disabled
    ctx.monkeypatch.setenv("ADMIN_TOKEN", "admin-token")
    for method, path, body in calls:
        assert (await ctx.http.request(method, path, json=body)).status_code == 401, path
    assert (await ctx.db.products.find_one({"_id": ObjectId(pid)}))["current_price"] == 1000.0  # nobody faked a price
    ok = await ctx.http.post("/api/price-history/", json=price, headers={"X-Admin-Token": "admin-token"})
    assert ok.status_code == 201
    assert (await ctx.http.get("/api/products/?sort_by=$where")).status_code == 422


# ── rate limiting ─────────────────────────────────────────────────────────────
@scenario
async def test_public_endpoints_are_rate_limited(ctx):
    ctx.monkeypatch.delenv("RATE_LIMIT_DISABLED")
    codes = [(await ctx.http.post("/api/auth/request", json={"email": "bad"})).status_code for _ in range(7)]
    assert codes == [422] * 5 + [429] * 2                                    # five tries per five minutes
    limited = await ctx.http.post("/api/auth/request", json={"email": "bad"})
    assert limited.headers["retry-after"] == "300" and "Too many requests" in limited.json()["detail"]
    # other endpoints have their own budget
    assert (await ctx.http.get("/api/home")).status_code == 200
    codes = [(await ctx.http.get("/api/go", params={"u": "https://evil.example"}, follow_redirects=False)).status_code for _ in range(62)]
    assert codes[:60] == [400] * 60 and codes[60:] == [429, 429]


def test_rate_limit_counts_per_client_in_memory():
    import asyncio
    import ratelimit

    async def run():
        ratelimit.reset_memory()
        a = [await ratelimit.hit("b", "1.1.1.1", 2, 60) for _ in range(3)]
        b = await ratelimit.hit("b", "2.2.2.2", 2, 60)
        return a, b
    import database
    saved, database.db = database.db, None
    try:
        assert asyncio.run(run()) == ([True, True, False], True)
    finally:
        database.db = saved
