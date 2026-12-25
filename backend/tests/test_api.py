import asyncio
import re

import pytest

from conftest import FakeCollection
from routers import search

OID = "507f1f77bcf86cd799439011"
ALERT = {"user_id": "u", "user_email": "a@example.com", "product_id": OID, "target_price": 10}
REVIEW = {"product_id": OID, "user_id": "u", "user_name": "n", "rating": 4, "title": "t", "body": "b"}
PRICE = {"product_id": OID, "seller_id": "s", "seller_name": "S", "price": 5}
PRODUCT = {"name": "n", "description": "d", "category": "c", "brand": "b", "current_price": 5}

DB_ENDPOINTS = [
    ("get", "/api/products/", None),
    ("get", "/api/products/search?q=tv", None),
    ("get", "/api/products/categories", None),
    ("get", "/api/products/resolve?title=tv", None),
    ("get", f"/api/products/{OID}", None),
    ("post", "/api/products/", PRODUCT),
    ("put", f"/api/products/{OID}", {"name": "x"}),
    ("delete", f"/api/products/{OID}", None),
    ("get", f"/api/products/{OID}/compare", None),
    ("get", f"/api/reviews/{OID}", None),
    ("get", f"/api/reviews/{OID}/summary", None),
    ("post", "/api/reviews/", REVIEW),
    ("post", f"/api/reviews/{OID}/helpful", None),
    ("delete", f"/api/reviews/{OID}", None),
    ("get", f"/api/price-history/{OID}", None),
    ("get", f"/api/price-history/{OID}/analytics", None),
    ("post", "/api/price-history/", PRICE),
    ("get", "/api/alerts/user/u1", None),
    ("post", "/api/alerts/", ALERT),
    ("delete", f"/api/alerts/{OID}", None),
    ("get", "/api/sellers/", None),
    ("post", "/api/sellers/?name=x", None),
]


def test_root(client, no_db):
    r = client.get("/")
    assert r.status_code == 200
    assert r.json()["message"] == "SmartBuyr API is running"


@pytest.mark.parametrize("method,path,body", DB_ENDPOINTS, ids=[f"{m} {p}" for m, p, _ in DB_ENDPOINTS])
def test_database_endpoints_return_503_without_database(client, no_db, method, path, body):
    r = client.request(method, path, json=body)
    assert r.status_code == 503, r.text
    assert r.json() == {"detail": "Database unavailable"}


def test_endpoints_that_need_no_database(client, no_db):
    assert client.get("/api/alerts/config").json() == {"email_configured": False}
    assert client.get("/api/search/suggestions?q=tv").json() == {"suggestions": []}


def test_live_search_works_without_database(client, no_db, monkeypatch):
    hit = {"title": "Phone", "price": 100.0, "source": "amazon"}
    monkeypatch.setattr(search, "search_amazon", lambda q, n: [hit])
    monkeypatch.setattr(search, "search_flipkart", lambda q, n: [])
    r = client.get("/api/search/?q=phone")
    assert r.status_code == 200
    body = r.json()
    assert body["results"] == [hit] and body["cached"] is False
    assert body["source_status"] == {"amazon": "ok", "flipkart": "empty"}


# ── Regex escaping ────────────────────────────────────────────────────────────
NASTY = "a.*("


def test_suggestions_escape_the_query(client, fake_db):
    r = client.get("/api/search/suggestions", params={"q": NASTY})
    assert r.status_code == 200
    (query, _projection), = fake_db.search_cache.named("find")
    pattern = query["query"]["$regex"]
    assert pattern == "^" + re.escape(NASTY)
    assert re.match(pattern, "a.*(x") and not re.match(pattern, "abc(")


def test_persist_escapes_the_title(fake_db):
    asyncio.run(search._persist_products([{"title": NASTY, "price": 10.0, "source": "amazon"}]))
    (query,), = fake_db.products.named("find_one")
    assert query["name"]["$regex"] == re.escape(NASTY)


def test_resolve_escapes_the_title(client, fake_db):
    assert client.get("/api/products/resolve", params={"title": NASTY}).status_code == 404
    (query,), = fake_db.products.named("find_one")
    assert query["name"]["$regex"] == re.escape(NASTY)


# ── Admin token ───────────────────────────────────────────────────────────────
def test_cache_clear_disabled_without_admin_token_env(client, fake_db, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    r = client.delete("/api/search/cache", headers={"X-Admin-Token": "anything"})
    assert r.status_code == 503 and "disabled" in r.json()["detail"]
    assert fake_db.search_cache.calls == []


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Token": "wrong"}, {"X-Admin-Token": ""}])
def test_cache_clear_rejects_missing_or_wrong_token(client, fake_db, monkeypatch, headers):
    monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
    assert client.delete("/api/search/cache", headers=headers).status_code == 401
    assert fake_db.search_cache.calls == []


def test_cache_clear_accepts_the_token(client, fake_db, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
    r = client.delete("/api/search/cache", headers={"X-Admin-Token": "s3cret-token"})
    assert r.status_code == 200 and r.json() == {"deleted": 3}


def test_cache_clear_with_token_but_no_database_is_503(client, no_db, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
    r = client.delete("/api/search/cache", headers={"X-Admin-Token": "s3cret-token"})
    assert r.status_code == 503 and r.json() == {"detail": "Database unavailable"}


# ── CORS ──────────────────────────────────────────────────────────────────────
def test_allowed_origins(monkeypatch):
    import main
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    default = main.allowed_origins()
    assert "https://smart-buyr-vssa.vercel.app" in default and "http://localhost:5173" in default
    monkeypatch.setenv("ALLOWED_ORIGINS", " https://a.example/ , https://b.example ,")
    assert main.allowed_origins() == ["https://a.example", "https://b.example"]


def test_cors_header_for_a_default_origin(client, no_db):
    r = client.get("/", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in client.get("/", headers={"Origin": "https://evil.example"}).headers


# ── Price refresh: prices kept in step, alerts triggered ─────────────────────
def test_price_refresh_updates_prices_and_triggers_alerts(fake_db):
    fake_db._collections["products"] = FakeCollection(
        find_one={"_id": "p1", "name": "Phone", "lowest_price": 100, "highest_price": 200})
    fake_db._collections["alerts"] = FakeCollection(find=[
        {"_id": "hit", "target_price": 95, "triggered": False, "user_email": "a@example.com"},
        {"_id": "equal", "target_price": 90, "triggered": False, "user_email": "a@example.com"},
        {"_id": "miss", "target_price": 80, "triggered": False, "user_email": "a@example.com"},
    ])
    asyncio.run(search._persist_products([{"title": "Phone", "price": 90.0, "source": "flipkart"}]))

    sets = [update["$set"] for _f, update in fake_db.products.named("update_one")]
    assert any(s.get("current_price") == 90.0 and s.get("lowest_price") == 90.0 and "highest_price" not in s for s in sets)
    assert len(fake_db.price_history.named("insert_one")) == 1

    triggered = {f["_id"]: u["$set"] for f, u in fake_db.alerts.named("update_one") if u.get("$set", {}).get("triggered")}
    assert set(triggered) == {"hit", "equal"}
    assert all(s["triggered_at"] is not None for s in triggered.values())
