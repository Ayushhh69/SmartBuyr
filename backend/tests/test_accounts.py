"""Sign-in, sessions, ownership on every account route, the anonymous-to-account merge, export and deletion."""
import base64
import json
import re
import time
from datetime import datetime, timedelta

import pytest
from bson import ObjectId

import auth
from routers import auth as auth_routes
from support import FakeHTTP, FakeResponse, scenario

OID = "507f1f77bcf86cd799439011"


def code_in(msg):
    return re.search(r"code is (\d{6})", msg.get_content()).group(1)


# ── sign up and verify ────────────────────────────────────────────────────────
@scenario
async def test_sign_up_with_emailed_code(ctx):
    ctx.enable_email()
    ctx.monkeypatch.setenv("APP_URL", "http://localhost:5305")
    assert (await ctx.http.get("/api/auth/me")).json() == {"user": None, "email_sign_in": True, "google_sign_in": False}

    r = await ctx.http.post("/api/auth/request", json={"email": "  New.User@Example.com "})
    assert r.status_code == 200 and r.json() == {"sent": True, "expires_in_minutes": 15}
    (mail,) = ctx.outbox
    assert mail["To"] == "new.user@example.com" and "sign-in code" in mail["Subject"]
    assert "http://localhost:5305/?view=signin&token=" in mail.get_content()
    # nothing readable is stored: the code and the link token are kept only as keyed digests
    pending = await ctx.db.login_codes.find_one({"_id": "new.user@example.com"})
    code = code_in(mail)
    assert code not in json.dumps(pending, default=str) and len(pending["code_hash"]) == 64
    assert await ctx.db.users.count_documents({}) == 0                     # no account until the address is proved

    r = await ctx.http.post("/api/auth/verify", json={"email": "new.user@example.com", "code": code})
    assert r.status_code == 200
    user = r.json()["user"]
    assert user["email"] == "new.user@example.com" and user["email_verified"] is True
    cookie = r.headers["set-cookie"].lower()
    assert "sb_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    assert "secure" not in cookie                                           # http://localhost in this test
    me = (await ctx.http.get("/api/auth/me")).json()
    assert me["user"]["id"] == user["id"]
    # the session token itself is not in the database
    token = ctx.http.cookies["sb_session"]
    session = await ctx.db.sessions.find_one({})
    assert session["_id"] != token and session["_id"] == auth.digest(token)
    assert session["expires_at"] > datetime.utcnow() + timedelta(days=29)

    # the code worked once
    again = await ctx.browser().post("/api/auth/verify", json={"email": "new.user@example.com", "code": code})
    assert again.status_code == 400

    # signing in again later reuses the account
    assert (await ctx.sign_in("new.user@example.com", ctx.browser()))["id"] == user["id"]
    assert await ctx.db.users.count_documents({}) == 1


@scenario
async def test_cookie_is_secure_on_https_deployments(ctx):
    ctx.enable_email()
    ctx.monkeypatch.setenv("APP_URL", "https://smartbuyr.example")
    await ctx.http.post("/api/auth/request", json={"email": "a@example.com"})
    r = await ctx.http.post("/api/auth/verify", json={"email": "a@example.com", "code": code_in(ctx.outbox[0])})
    assert "secure" in r.headers["set-cookie"].lower()


@scenario
async def test_sign_in_with_the_emailed_link(ctx):
    ctx.enable_email()
    ctx.monkeypatch.setenv("APP_URL", "http://localhost:5305")
    await ctx.http.post("/api/auth/request", json={"email": "link@example.com"})
    token = re.search(r"token=(\S+)", ctx.outbox[0].get_content()).group(1)
    assert (await ctx.http.post("/api/auth/verify", json={"token": token + "x"})).status_code == 400
    r = await ctx.http.post("/api/auth/verify", json={"token": token})
    assert r.status_code == 200 and r.json()["user"]["email"] == "link@example.com"
    assert (await ctx.browser().post("/api/auth/verify", json={"token": token})).status_code == 400     # single use


@scenario
async def test_wrong_codes_expiry_and_resend_throttle(ctx):
    ctx.enable_email()
    email = "careful@example.com"
    await ctx.http.post("/api/auth/request", json={"email": email})
    code = code_in(ctx.outbox[0])
    wrong = "000000" if code != "000000" else "111111"
    # asking again straight away is refused, and no second email goes out
    assert (await ctx.http.post("/api/auth/request", json={"email": email})).status_code == 429
    assert len(ctx.outbox) == 1
    for _ in range(5):
        r = await ctx.http.post("/api/auth/verify", json={"email": email, "code": wrong})
        assert r.status_code == 400 and "not right" in r.json()["detail"]
    # after five wrong tries even the right code is dead
    r = await ctx.http.post("/api/auth/verify", json={"email": email, "code": code})
    assert r.status_code == 400 and "Too many" in r.json()["detail"]
    assert (await ctx.http.get("/api/auth/me")).json()["user"] is None

    # an expired code
    await ctx.db.login_codes.delete_many({})
    await ctx.http.post("/api/auth/request", json={"email": email})
    await ctx.db.login_codes.update_one({"_id": email}, {"$set": {"expires_at": datetime.utcnow() - timedelta(seconds=1)}})
    r = await ctx.http.post("/api/auth/verify", json={"email": email, "code": code_in(ctx.outbox[1])})
    assert r.status_code == 400 and "expired" in r.json()["detail"]
    assert (await ctx.http.post("/api/auth/verify", json={"email": email, "code": "12"})).status_code == 422
    assert (await ctx.http.post("/api/auth/request", json={"email": "not-an-address"})).status_code == 422


@scenario
async def test_sign_in_says_when_it_cannot_work(ctx):
    r = await ctx.http.post("/api/auth/request", json={"email": "a@example.com"})          # SMTP not set up
    assert r.status_code == 503 and "cannot send email" in r.json()["detail"]
    assert (await ctx.http.get("/api/auth/me")).json()["email_sign_in"] is False
    ctx.enable_email(fail=True)
    r = await ctx.http.post("/api/auth/request", json={"email": "a@example.com"})
    assert r.status_code == 502 and await ctx.db.login_codes.count_documents({}) == 0
    # production without SECRET_KEY: refused rather than run on a throwaway key
    ctx.enable_email()
    ctx.monkeypatch.delenv("SECRET_KEY")
    ctx.monkeypatch.setenv("APP_ENV", "production")
    r = await ctx.http.post("/api/auth/request", json={"email": "a@example.com"})
    assert r.status_code == 503 and "SECRET_KEY" in r.json()["detail"]


@scenario
async def test_logout_and_expired_session(ctx):
    ctx.enable_email()
    await ctx.sign_in("out@example.com")
    token = ctx.http.cookies["sb_session"]
    await ctx.db.sessions.update_one({}, {"$set": {"expires_at": datetime.utcnow() - timedelta(seconds=1)}})
    assert (await ctx.http.get("/api/auth/me")).json()["user"] is None
    assert (await ctx.http.get("/api/alerts/")).status_code == 401
    await ctx.db.sessions.update_one({}, {"$set": {"expires_at": datetime.utcnow() + timedelta(days=1)}})
    assert (await ctx.http.get("/api/alerts/")).status_code == 200
    r = await ctx.http.post("/api/auth/logout")
    assert r.status_code == 200 and await ctx.db.sessions.count_documents({}) == 0
    # the old token is dead even if someone kept it
    other = ctx.browser()
    other.cookies.set("sb_session", token)
    assert (await other.get("/api/alerts/")).status_code == 401
    other.cookies.set("sb_session", "made-up-token")
    assert (await other.get("/api/alerts/")).status_code == 401


# ── ownership ─────────────────────────────────────────────────────────────────
ACCOUNT_ROUTES = [
    ("get", "/api/alerts/", None),
    ("get", f"/api/alerts/user/{OID}", None),
    ("post", "/api/alerts/", {"product_id": OID, "target_price": 10}),
    ("delete", f"/api/alerts/{OID}", None),
    ("post", f"/api/alerts/{OID}/rearm", None),
    ("get", "/api/me/items/saved", None),
    ("get", "/api/me/items/recent", None),
    ("put", "/api/me/items/saved", {"key": "pid:" + OID}),
    ("delete", "/api/me/items/saved?key=x", None),
    ("post", "/api/me/merge", {}),
    ("get", "/api/me/export", None),
    ("delete", "/api/me", {"confirm": "a@example.com"}),
    ("post", "/api/reviews/", {"product_id": OID, "user_id": "u", "user_name": "n", "rating": 4, "title": "t", "body": "b"}),
]


@pytest.mark.parametrize("method,path,body", ACCOUNT_ROUTES, ids=[f"{m} {p}" for m, p, _ in ACCOUNT_ROUTES])
def test_account_routes_need_a_session(monkeypatch, method, path, body):
    @scenario
    async def run(ctx):
        r = await ctx.http.request(method, path, json=body)
        assert r.status_code == 401, r.text
        assert r.json() == {"detail": "Sign in to do this"}
    run(monkeypatch)


@scenario
async def test_alerts_belong_to_their_account(ctx):
    ctx.enable_email()
    alice, bob = ctx.http, ctx.browser()
    a = await ctx.sign_in("alice@example.com", alice)
    b = await ctx.sign_in("bob@example.com", bob)
    pid = await ctx.product()

    # the body cannot name another owner or another address
    r = await alice.post("/api/alerts/", json={"product_id": pid, "target_price": 900, "user_id": b["id"], "user_email": "evil@example.com"})
    assert r.status_code == 201
    aid = r.json()["id"]
    stored = await ctx.db.alerts.find_one({"_id": ObjectId(aid)})
    assert stored["user_id"] == a["id"] and stored["user_email"] == "alice@example.com"
    assert (await ctx.db.products.find_one({"_id": ObjectId(pid)}))["tracked"] is True

    assert [x["_id"] for x in (await alice.get("/api/alerts/")).json()] == [aid]
    assert (await bob.get("/api/alerts/")).json() == []
    # the old per-user route answers only for the caller's own id
    assert (await bob.get(f"/api/alerts/user/{a['id']}")).status_code == 403
    assert len((await alice.get(f"/api/alerts/user/{a['id']}")).json()) == 1
    # bob cannot delete or re-arm alice's alert, and is told nothing about it
    assert (await bob.delete(f"/api/alerts/{aid}")).status_code == 404
    assert (await bob.post(f"/api/alerts/{aid}/rearm")).status_code == 404
    assert await ctx.db.alerts.count_documents({}) == 1
    assert (await alice.delete(f"/api/alerts/{aid}")).status_code == 200
    assert await ctx.db.alerts.count_documents({}) == 0
    assert (await alice.delete("/api/alerts/not-an-id")).status_code == 400


@scenario
async def test_alert_validation_and_rearm(ctx):
    ctx.enable_email()
    user = await ctx.sign_in("v@example.com")
    pid = await ctx.product()
    post = lambda body: ctx.http.post("/api/alerts/", json={"product_id": pid, **body})    # noqa: E731
    assert (await post({"kind": "target"})).status_code == 422
    assert (await post({"kind": "target", "target_price": -5})).status_code == 422
    assert (await post({"kind": "lowest_in_days", "days": 3})).status_code == 422
    assert (await post({"kind": "drop_percent", "percent": 95})).status_code == 422
    assert (await post({"kind": "nonsense"})).status_code == 422
    assert (await ctx.http.post("/api/alerts/", json={"product_id": OID, "target_price": 5})).status_code == 404
    for body in ({"kind": "target", "target_price": 900}, {"kind": "lowest_in_days", "days": 30},
                 {"kind": "drop_percent", "percent": 10}, {"kind": "any_drop"}, {"kind": "back_in_stock"}):
        assert (await post(body)).status_code == 201, body
    assert (await post({"kind": "any_drop"})).status_code == 409                          # the same alert twice
    mine = (await ctx.http.get("/api/alerts/")).json()
    assert {a["kind"] for a in mine} == {"target", "lowest_in_days", "drop_percent", "any_drop", "back_in_stock"}
    assert all(a["current_price"] == 1000.0 and "notify_claim" not in a for a in mine)

    # fire one, then re-arm it: it watches again, measured from today's price
    import alerts_engine
    await ctx.db.products.update_one({"_id": ObjectId(pid)}, {"$set": {"current_price": 850.0}})
    await alerts_engine.check_alerts(ctx.db, pid, 850.0, prev_price=1000.0)
    fired = {a["kind"]: a for a in (await ctx.http.get("/api/alerts/")).json()}
    assert fired["target"]["triggered"] and fired["target"]["notified"] and fired["drop_percent"]["triggered"]
    assert len(ctx.mails_to("v@example.com")) == 1 + 3                                     # sign-in code + three alerts
    r = await ctx.http.post(f"/api/alerts/{fired['drop_percent']['_id']}/rearm")
    assert r.status_code == 200
    again = await ctx.db.alerts.find_one({"_id": ObjectId(fired["drop_percent"]["_id"])})
    assert again["triggered"] is False and again["notified"] is False and again["current_price_at_creation"] == 850.0
    assert again["user_id"] == user["id"]


@scenario
async def test_watchlist_follows_the_account_across_browsers(ctx):
    ctx.enable_email()
    laptop, phone, stranger = ctx.http, ctx.browser(), ctx.browser()
    await ctx.sign_in("me@example.com", laptop)
    pid = await ctx.product(tracked=False)
    r = await laptop.put("/api/me/items/saved", json={"key": f"pid:{pid}", "price": 1000,
                                                      "item": {"_id": pid, "name": "Test Phone", "junk": {"x": 1}, "image_url": "h" * 900}})
    assert r.status_code == 200
    await laptop.put("/api/me/items/recent", json={"key": "url:https://www.amazon.in/dp/B0X", "item": {"title": "Seen"}, "price": 5})
    assert (await ctx.db.products.find_one({"_id": ObjectId(pid)}))["tracked"] is True     # the tracker now follows it

    await ctx.sign_in("me@example.com", phone)
    saved = (await phone.get("/api/me/items/saved")).json()["items"]
    assert [s["key"] for s in saved] == [f"pid:{pid}"]
    assert saved[0]["current_price"] == 1000.0 and saved[0]["item"]["name"] == "Test Phone"
    assert "junk" not in saved[0]["item"] and len(saved[0]["item"]["image_url"]) == 500    # snapshots are trimmed
    assert [s["item"]["title"] for s in (await phone.get("/api/me/items/recent")).json()["items"]] == ["Seen"]

    await ctx.sign_in("someone.else@example.com", stranger)
    assert (await stranger.get("/api/me/items/saved")).json() == {"items": []}
    assert (await stranger.delete("/api/me/items/saved", params={"key": f"pid:{pid}"})).status_code == 404
    assert (await phone.delete("/api/me/items/saved", params={"key": f"pid:{pid}"})).status_code == 200
    assert (await laptop.get("/api/me/items/saved")).json() == {"items": []}
    assert (await laptop.get("/api/me/items/nonsense")).status_code == 404


# ── anonymous browser -> account ──────────────────────────────────────────────
@scenario
async def test_first_sign_in_merges_what_the_browser_had(ctx):
    ctx.enable_email()
    pid = await ctx.product()
    device = "0b9c2f6e-1c1d-4b8e-9a51-5d2f3c4b5a69"
    # an alert made before accounts existed, owned by the browser's random id
    await ctx.db.alerts.insert_one({"user_id": device, "user_email": "typed@example.com", "product_id": pid,
                                    "product_name": "Test Phone", "target_price": 900.0, "triggered": False})
    await ctx.db.alerts.insert_one({"user_id": "another-browser", "product_id": pid, "target_price": 1.0, "triggered": False})
    user = await ctx.sign_in("merge@example.com")
    # the account already has one saved item of its own
    await ctx.http.put("/api/me/items/saved", json={"key": "cat:1", "item": {"name": "Mine"}, "price": 111})

    local = {
        "device_id": device,
        "saved": [{"key": f"pid:{pid}", "item": {"_id": pid, "name": "Test Phone"}, "price": 1000, "at": "2026-06-01T10:00:00.000Z"},
                  {"key": "cat:1", "item": {"name": "Browser copy"}, "price": 999, "at": "2026-06-02T10:00:00.000Z"},
                  {"key": "url:https://www.flipkart.com/x/p/itm1?pid=TVSDD2DSPYU3BFZY", "item": {"title": "A search result"}, "price": 5}],
        "recent": [{"key": "t:amazon:Seen", "item": {"title": "Seen"}, "price": 7, "at": "2026-06-03T10:00:00Z"}],
    }
    r = await ctx.http.post("/api/me/merge", json=local)
    assert r.status_code == 200 and r.json() == {"merged": {"saved": 2, "recent": 1, "alerts": 1}}
    saved = {s["key"]: s for s in (await ctx.http.get("/api/me/items/saved")).json()["items"]}
    assert len(saved) == 3                                                   # nothing lost
    assert saved["cat:1"]["item"]["name"] == "Mine" and saved["cat:1"]["price"] == 111     # the account's own entry wins
    assert saved[f"pid:{pid}"]["at"].startswith("2026-06-01T10:00:00")     # the original date is kept
    mine = (await ctx.http.get("/api/alerts/")).json()
    assert len(mine) == 1 and mine[0]["user_id"] == user["id"] and mine[0]["user_email"] == "merge@example.com"
    assert await ctx.db.alerts.count_documents({"user_id": "another-browser"}) == 1

    # merging again changes nothing
    r = await ctx.http.post("/api/me/merge", json=local)
    assert r.json() == {"merged": {"saved": 0, "recent": 0, "alerts": 0}}
    assert len((await ctx.http.get("/api/me/items/saved")).json()["items"]) == 3


@scenario
async def test_merge_cannot_take_another_accounts_alerts(ctx):
    ctx.enable_email()
    victim_http = ctx.browser()
    victim = await ctx.sign_in("victim@example.com", victim_http)
    pid = await ctx.product()
    await victim_http.post("/api/alerts/", json={"product_id": pid, "target_price": 900})
    await ctx.sign_in("thief@example.com")
    r = await ctx.http.post("/api/me/merge", json={"device_id": victim["id"]})
    assert r.json()["merged"]["alerts"] == 0
    assert await ctx.db.alerts.count_documents({"user_id": victim["id"]}) == 1
    assert (await ctx.http.get("/api/alerts/")).json() == []


# ── cross-site requests ───────────────────────────────────────────────────────
@scenario
async def test_cookie_is_ignored_on_writes_from_another_site(ctx):
    ctx.enable_email()
    await ctx.sign_in("csrf@example.com")
    pid = await ctx.product()
    body = {"product_id": pid, "target_price": 900}
    r = await ctx.http.post("/api/alerts/", json=body, headers={"Origin": "https://evil.example"})
    assert r.status_code == 401 and await ctx.db.alerts.count_documents({}) == 0
    r = await ctx.http.request("DELETE", "/api/me", json={"confirm": "csrf@example.com"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 401 and await ctx.db.users.count_documents({}) == 1
    # the site's own origin, and an allowed one, are fine
    assert (await ctx.http.post("/api/alerts/", json=body, headers={"Origin": "http://localhost:5173"})).status_code == 201
    assert (await ctx.http.post("/api/alerts/", json={**body, "target_price": 800}, headers={"Origin": "http://test"})).status_code == 201


# ── export and deletion ───────────────────────────────────────────────────────
@scenario
async def test_export_and_delete_account(ctx):
    ctx.enable_email()
    other_http = ctx.browser()
    other = await ctx.sign_in("stays@example.com", other_http)
    user = await ctx.sign_in("leaver@example.com")
    pid = await ctx.product()
    await ctx.http.post("/api/alerts/", json={"product_id": pid, "target_price": 900})
    await other_http.post("/api/alerts/", json={"product_id": pid, "target_price": 800})
    await ctx.http.put("/api/me/items/saved", json={"key": f"pid:{pid}", "item": {"name": "Test Phone"}, "price": 1000})
    await ctx.http.put("/api/me/items/recent", json={"key": "t:x", "item": {"title": "Seen"}})
    await ctx.http.get(f"/api/go?pid={pid}&store=amazon", follow_redirects=False)

    r = await ctx.http.get("/api/me/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["account"]["email"] == "leaver@example.com"
    assert len(data["watchlist"]) == 1 and len(data["recently_viewed"]) == 1 and len(data["alerts"]) == 1
    assert data["alerts"][0]["target_price"] == 900.0 and "notify_claim" not in data["alerts"][0]
    assert data["store_link_clicks"] == [{"product_id": pid, "store": "amazon", "at": data["store_link_clicks"][0]["at"]}]
    assert "stays@example.com" not in r.text                                 # nobody else's data

    assert (await ctx.http.request("DELETE", "/api/me", json={"confirm": "wrong@example.com"})).status_code == 422
    r = await ctx.http.request("DELETE", "/api/me", json={"confirm": " Leaver@example.com "})
    assert r.status_code == 200 and r.json() == {"deleted": True}
    uid = user["id"]
    assert await ctx.db.users.count_documents({"email": "leaver@example.com"}) == 0
    assert await ctx.db.user_items.count_documents({"user_id": uid}) == 0
    assert await ctx.db.alerts.count_documents({"user_id": uid}) == 0
    assert await ctx.db.sessions.count_documents({"user_id": ObjectId(uid)}) == 0
    click = await ctx.db.clicks.find_one({})
    assert click["user_id"] is None and click["product_id"] == pid           # the count stays, the person does not
    assert (await ctx.http.get("/api/auth/me")).json()["user"] is None
    # the other account is untouched
    assert await ctx.db.alerts.count_documents({"user_id": other["id"]}) == 1
    assert (await other_http.get("/api/auth/me")).json()["user"]["email"] == "stays@example.com"


# ── reviews are written by the signed-in account ──────────────────────────────
@scenario
async def test_review_author_is_the_account(ctx):
    ctx.enable_email()
    user = await ctx.sign_in("reviewer@example.com")
    pid = await ctx.product()
    body = {"product_id": pid, "user_id": "someone-else", "user_name": "R", "rating": 5, "title": "Great", "body": "great phone", "verified": True}
    r = await ctx.http.post("/api/reviews/", json=body)
    assert r.status_code == 201 and r.json()["sentiment"] == "positive"
    stored = await ctx.db.reviews.find_one({})
    assert stored["user_id"] == user["id"] and stored["verified"] is False
    assert (await ctx.http.post("/api/reviews/", json={**body, "rating": 9})).status_code == 422
    assert (await ctx.http.post("/api/reviews/", json={**body, "product_id": OID})).status_code == 404


# ── Google sign-in (the token endpoint is faked; nothing leaves the machine) ──
def id_token(**claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"e30.{payload}.sig"


@scenario
async def test_google_sign_in(ctx):
    r = await ctx.http.get("/api/auth/google/start", follow_redirects=False)
    assert r.status_code == 503                                              # off without its keys
    ctx.monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-id.apps.googleusercontent.com")
    ctx.monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret")
    ctx.monkeypatch.setenv("APP_URL", "http://test")
    assert (await ctx.http.get("/api/auth/me")).json()["google_sign_in"] is True

    r = await ctx.http.get("/api/auth/google/start", follow_redirects=False)
    assert r.status_code == 302
    target = httpx_url(r.headers["location"])
    assert target["base"] == "https://accounts.google.com/o/oauth2/v2/auth"
    assert target["client_id"] == "client-id.apps.googleusercontent.com" and target["response_type"] == "code"
    assert target["redirect_uri"] == "http://test/api/auth/google/callback" and "openid" in target["scope"]
    state, nonce = target["state"], target["nonce"]

    def token_endpoint(claims):
        fake = FakeHTTP().on("oauth2.googleapis.com/token", FakeResponse(200, {"id_token": id_token(**claims)}))
        ctx.monkeypatch.setattr(auth_routes, "http", fake)
        return fake

    good = {"iss": "https://accounts.google.com", "aud": "client-id.apps.googleusercontent.com", "sub": "g-123",
            "email": "Person@Gmail.com", "email_verified": True, "exp": time.time() + 600, "nonce": nonce}

    # a callback that did not start in this browser
    token_endpoint(good)
    assert (await ctx.http.get("/api/auth/google/callback?code=c&state=forged", follow_redirects=False)).status_code == 400
    assert (await ctx.browser().get(f"/api/auth/google/callback?code=c&state={state}", follow_redirects=False)).status_code == 302
    assert await ctx.db.users.count_documents({}) == 0
    # tokens that must be refused
    for bad in ({**good, "aud": "another-app"}, {**good, "iss": "https://evil.example"}, {**good, "exp": time.time() - 5},
                {**good, "nonce": "other"}, {**good, "email_verified": False}):
        token_endpoint(bad)
        r = await ctx.http.get(f"/api/auth/google/callback?code=c&state={state}", follow_redirects=False)
        assert r.status_code == 400, bad
    assert await ctx.db.users.count_documents({}) == 0

    fake = token_endpoint(good)
    r = await ctx.http.get(f"/api/auth/google/callback?code=the-code&state={state}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "http://test/?view=account"
    sent = fake.calls[0]["data"]
    assert sent["code"] == "the-code" and sent["grant_type"] == "authorization_code" and sent["client_secret"] == "client-secret"
    me = (await ctx.http.get("/api/auth/me")).json()["user"]
    assert me["email"] == "person@gmail.com" and me["email_verified"] is True and me["google"] is True


def httpx_url(location):
    from urllib.parse import parse_qsl, urlsplit
    parts = urlsplit(location)
    return {"base": f"{parts.scheme}://{parts.netloc}{parts.path}", **dict(parse_qsl(parts.query))}
