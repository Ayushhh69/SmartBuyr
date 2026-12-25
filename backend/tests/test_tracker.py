"""
The scheduled tracker: what is due, the lock, backoff, alert kinds, and one
email per alert even when two runs overlap. Runs on the in-memory database by
default and on a real MongoDB when TEST_MONGO_URL is set.
"""
import asyncio
from datetime import datetime, timedelta

import pytest
from bson import ObjectId

import alerts_engine
import catalog
import tracker
from providers import ProviderError
from support import offer, scenario

NOW = datetime(2026, 6, 30, 12, 0, 0)


async def account(ctx, email="owner@example.com", verified=True):
    res = await ctx.db.users.insert_one({"email": email, "email_verified": verified, "created_at": NOW})
    return str(res.inserted_id)


async def alert(ctx, pid, uid, **fields):
    doc = {"user_id": uid, "user_email": "ignored@example.com", "product_id": pid, "product_name": "Test Phone",
           "kind": "target", "target_price": 900.0, "current_price_at_creation": 1000.0, "triggered": False,
           "notified": False, "notify_attempts": 0, "notify_claim": None, "created_at": NOW}
    doc.update(fields)
    res = await ctx.db.alerts.insert_one(doc)
    return res.inserted_id


# ── scheduling ────────────────────────────────────────────────────────────────
@scenario
async def test_only_due_tracked_products_are_checked(ctx):
    fx = ctx.enable_fixture()
    for sid in ("B0DUE00001", "B0NEVER001", "B0LATER001", "B0UNTRACK1"):
        fx.put(offer(store_id=sid, price=950.0))
    due = await ctx.product(store_id="B0DUE00001", next_check_at=NOW - timedelta(minutes=1))
    never = await ctx.product(store_id="B0NEVER001", next_check_at=None)
    later = await ctx.product(store_id="B0LATER001", next_check_at=NOW + timedelta(hours=1))
    untracked = await ctx.product(store_id="B0UNTRACK1", tracked=False)
    no_id = await ctx.product(store_id=None)

    run = await tracker.run_once(ctx.db, ctx.registry, trigger="test", now=NOW)
    assert (run["status"], run["checked"], run["updated"], run["failed"]) == ("ok", 2, 2, 0)
    assert sorted(c[2] for c in fx.calls) == ["B0DUE00001", "B0NEVER001"]

    for pid in (due, never):
        p = await ctx.db.products.find_one({"_id": ObjectId(pid)})
        assert p["current_price"] == 950.0 and p["lowest_price"] == 950.0
        assert p["next_check_at"] == NOW + timedelta(minutes=360)            # the default interval
        hist = await ctx.db.price_history.find({"product_id": pid}).to_list(10)
        assert [(h["price"], h["timestamp"], h["source"]) for h in hist] == [(950.0, NOW, "fixture")]
    for pid in (later, untracked, no_id):
        assert (await ctx.db.products.find_one({"_id": ObjectId(pid)}))["current_price"] == 1000.0
        assert await ctx.db.price_history.count_documents({"product_id": pid}) == 0

    # nothing is due straight afterwards; everything is due again after the interval
    again = await tracker.run_once(ctx.db, ctx.registry, now=NOW + timedelta(minutes=5))
    assert again["checked"] == 0
    much_later = await tracker.run_once(ctx.db, ctx.registry, now=NOW + timedelta(minutes=361))
    assert (much_later["checked"], much_later["unchanged"], much_later["updated"]) == (3, 2, 1)   # the third was never checked before

    stored = await ctx.db.tracker_runs.find({}).sort("started_at", 1).to_list(10)
    assert [r["status"] for r in stored] == ["ok", "ok", "ok"] and stored[0]["trigger"] == "test"
    st = await tracker.status(ctx.db, NOW + timedelta(minutes=362))
    assert st["tracked_products"] == 4 and st["last_run"]["checked"] == 3 and st["running"] is False
    assert st["next_product_due_at"] is not None and st["interval_minutes"] == 360


@scenario
async def test_interval_and_batch_come_from_the_environment(ctx):
    ctx.monkeypatch.setenv("TRACKER_INTERVAL_MINUTES", "30")
    ctx.monkeypatch.setenv("TRACKER_BATCH_SIZE", "2")
    fx = ctx.enable_fixture()
    for i in range(3):
        fx.put(offer(store_id=f"B0BATCH00{i}"))
        await ctx.product(store_id=f"B0BATCH00{i}", next_check_at=NOW - timedelta(minutes=10 - i))
    run = await tracker.run_once(ctx.db, ctx.registry, now=NOW)
    assert run["checked"] == 2                                              # the oldest two; the third waits
    assert [c[2] for c in fx.calls] == ["B0BATCH000", "B0BATCH001"]
    p = await ctx.db.products.find_one({"store_id": "B0BATCH000"})
    assert p["next_check_at"] == NOW + timedelta(minutes=30)


# ── lock ──────────────────────────────────────────────────────────────────────
@scenario
async def test_lock_is_exclusive_and_expires(ctx):
    assert await tracker.acquire_lock(ctx.db, "a", 60, NOW) is True
    assert await tracker.acquire_lock(ctx.db, "b", 60, NOW + timedelta(seconds=30)) is False
    lock = await ctx.db.locks.find_one({"_id": tracker.LOCK_ID})
    assert lock["owner"] == "a"
    # a run that died leaves an expired lock, which the next run takes
    assert await tracker.acquire_lock(ctx.db, "b", 60, NOW + timedelta(seconds=61)) is True
    # releasing someone else's lock does nothing
    await tracker.release_lock(ctx.db, "a")
    assert await tracker.acquire_lock(ctx.db, "c", 60, NOW + timedelta(seconds=62)) is False
    await tracker.release_lock(ctx.db, "b")
    assert await tracker.acquire_lock(ctx.db, "c", 60, NOW + timedelta(seconds=63)) is True
    assert await ctx.db.locks.count_documents({}) == 1


@scenario
async def test_a_run_is_skipped_while_another_holds_the_lock(ctx):
    fx = ctx.enable_fixture()
    fx.put(offer())
    await ctx.product()
    assert await tracker.acquire_lock(ctx.db, "someone-else", 900, NOW)
    run = await tracker.run_once(ctx.db, ctx.registry, now=NOW + timedelta(seconds=5))
    assert run["status"] == "skipped" and fx.calls == []
    assert await ctx.db.tracker_runs.count_documents({}) == 0
    assert (await tracker.status(ctx.db, NOW + timedelta(seconds=5)))["running"] is True


@scenario
async def test_two_concurrent_runs_do_not_overlap(ctx):
    fx = ctx.enable_fixture()
    for i in range(4):
        fx.put(offer(store_id=f"B0RACE000{i}", price=900.0))
        await ctx.product(store_id=f"B0RACE000{i}")
    runs = await asyncio.gather(*[tracker.run_once(ctx.db, ctx.registry, trigger=f"r{i}") for i in range(3)])
    assert sorted(r["status"] for r in runs) == ["ok", "skipped", "skipped"]
    assert len(fx.calls) == 4                                               # each product fetched once, not three times
    assert await ctx.db.price_history.count_documents({}) == 4
    # the lock is free again afterwards
    assert (await ctx.db.locks.find_one({"_id": tracker.LOCK_ID}))["locked_until"] is None


@scenario
async def test_the_lock_is_released_when_a_run_crashes(ctx):
    ctx.enable_fixture()
    await ctx.product()

    async def boom(*a, **k):
        raise RuntimeError("database fell over")
    ctx.monkeypatch.setattr(tracker, "due_products", boom)
    with pytest.raises(RuntimeError):
        await tracker.run_once(ctx.db, ctx.registry)
    assert (await ctx.db.locks.find_one({"_id": tracker.LOCK_ID}))["locked_until"] is None


# ── backoff ───────────────────────────────────────────────────────────────────
@scenario
async def test_a_failing_product_waits_longer_each_time(ctx):
    fx = ctx.enable_fixture()
    fx.put(offer())
    pid = await ctx.product()
    fx.fail["amazon"] = "error"
    waits, clock = [], NOW
    for _ in range(4):
        run = await tracker.run_once(ctx.db, ctx.registry, now=clock, force=True)
        assert (run["status"], run["failed"]) == ("failed", 1) and run["errors"][0]["source"] == "fixture"
        p = await ctx.db.products.find_one({"_id": ObjectId(pid)})
        waits.append((p["next_check_at"] - clock).total_seconds())
        clock += timedelta(days=1)
    assert waits == [900, 1800, 3600, 7200]                                 # 15 min, doubling
    assert p["fail_count"] == 4 and "fixture failure" in p["last_error"]
    assert await ctx.db.price_history.count_documents({}) == 0             # a failed check writes no price
    st = await tracker.status(ctx.db, clock)
    assert st["failing_products"][0]["fail_count"] == 4 and st["last_run"]["status"] == "failed"

    # it recovers: the count resets and the normal interval resumes
    fx.fail.clear()
    run = await tracker.run_once(ctx.db, ctx.registry, now=clock, force=True)
    p = await ctx.db.products.find_one({"_id": ObjectId(pid)})
    assert run["status"] == "ok" and p["fail_count"] == 0 and p["next_check_at"] == clock + timedelta(minutes=360)


@scenario
async def test_a_failing_source_is_left_alone_for_the_rest_of_the_run_and_then_backs_off(ctx):
    fx = ctx.enable_fixture()
    for i in range(6):
        fx.put(offer(store_id=f"B0FAIL000{i}"))
        await ctx.product(store_id=f"B0FAIL000{i}")
    fx.put(offer(store="flipkart", store_id="TVSDD2DSPYU3BFZY", price=500.0))
    await ctx.product(store="flipkart", store_id="TVSDD2DSPYU3BFZY")
    fx.fail["amazon"] = "error"
    # (the fixture answers for both stores under one name, so its failures are counted per provider)
    run = await tracker.run_once(ctx.db, ctx.registry, now=NOW)
    amazon_calls = [c for c in fx.calls if c[1] == "amazon"]
    assert len(amazon_calls) == 3 and run["failed"] == 3 and run["skipped"] >= 3   # stopped hammering after 3 in a row
    # the source is now backing off: the next run does not call it at all
    fx.calls.clear()
    run2 = await tracker.run_once(ctx.db, ctx.registry, now=NOW + timedelta(seconds=30))
    assert fx.calls == [] and run2["checked"] == 0 and run2["skipped"] > 0


@scenario
async def test_rate_limit_retry_after_is_honoured(ctx):
    fx = ctx.enable_fixture()
    fx.put(offer())
    pid = await ctx.product()
    ctx.monkeypatch.setenv("TRACKER_RETRY_BASE_SECONDS", "60")
    fx.fail["amazon"] = "rate"                                              # the fixture answers Retry-After: 30... below the base
    await tracker.run_once(ctx.db, ctx.registry, now=NOW)
    p = await ctx.db.products.find_one({"_id": ObjectId(pid)})
    assert (p["next_check_at"] - NOW).total_seconds() == 60
    assert ctx.registry.status["fixture"]["last_result"] == "rate_limited"


@scenario
async def test_a_product_the_source_no_longer_lists_counts_as_a_failure(ctx):
    ctx.enable_fixture()
    pid = await ctx.product(store_id="B0GONE0001")
    run = await tracker.run_once(ctx.db, ctx.registry, now=NOW)
    assert run["failed"] == 1 and "does not list" in run["errors"][0]["error"]
    assert (await ctx.db.products.find_one({"_id": ObjectId(pid)}))["fail_count"] == 1


# ── alerts fired by the tracker ───────────────────────────────────────────────
@scenario
async def test_each_alert_kind(ctx):
    ctx.enable_email()
    fx = ctx.enable_fixture()
    fx.put(offer(price=1000.0))
    pid = await ctx.product()
    uid = await account(ctx)
    await ctx.history(pid, [(20, 1000), (10, 980), (5, 990)], now=NOW)
    ids = {
        "target": await alert(ctx, pid, uid, target_price=900.0),
        "target_far": await alert(ctx, pid, uid, target_price=500.0),
        "drop10": await alert(ctx, pid, uid, kind="drop_percent", percent=10.0, target_price=None),
        "drop50": await alert(ctx, pid, uid, kind="drop_percent", percent=50.0, target_price=None),
        "low30": await alert(ctx, pid, uid, kind="lowest_in_days", days=30, target_price=None),
        "any": await alert(ctx, pid, uid, kind="any_drop", target_price=None),
        "stock": await alert(ctx, pid, uid, kind="back_in_stock", target_price=None),
    }

    async def state():
        return {k: (await ctx.db.alerts.find_one({"_id": v}))["triggered"] for k, v in ids.items()}

    # 985: a drop, but not to the target, not 10%, and not below the 30-day low of 980
    fx.set_price("amazon", "B0TEST0001", 985.0)
    await tracker.run_once(ctx.db, ctx.registry, now=NOW, force=True)
    assert await state() == {"target": False, "target_far": False, "drop10": False, "drop50": False,
                             "low30": False, "any": True, "stock": False}
    # 900: reaches the target, is exactly 10% down, and is the lowest in 30 days
    fx.set_price("amazon", "B0TEST0001", 900.0)
    await tracker.run_once(ctx.db, ctx.registry, now=NOW + timedelta(hours=7), force=True)
    assert await state() == {"target": True, "target_far": False, "drop10": True, "drop50": False,
                             "low30": True, "any": True, "stock": False}
    # out of stock, then back
    fx.set_price("amazon", "B0TEST0001", 900.0, in_stock=False)
    await tracker.run_once(ctx.db, ctx.registry, now=NOW + timedelta(hours=14), force=True)
    assert (await state())["stock"] is False
    fx.set_price("amazon", "B0TEST0001", 900.0, in_stock=True)
    await tracker.run_once(ctx.db, ctx.registry, now=NOW + timedelta(hours=21), force=True)
    assert (await state())["stock"] is True

    mails = ctx.mails_to("owner@example.com")
    assert len(mails) == 5 == len(ctx.outbox)                               # one per fired alert, to the account's address
    text = "\n".join(m.get_content() for m in mails)
    for phrase in ("has dropped in price", "has reached your target price", "has dropped 10.0% or more",
                   "lowest recorded price in 30 days", "is back in stock"):
        assert phrase in text
    assert "ignored@example.com" not in "".join(m["To"] for m in mails)   # never the address typed on the alert


def test_alert_rules_are_pure():
    assert alerts_engine.drop_reached(1000, 10, 900) and not alerts_engine.drop_reached(1000, 10, 900.01)
    assert not alerts_engine.drop_reached(None, 10, 1) and not alerts_engine.drop_reached(0, 10, 0)
    assert alerts_engine.lowest_in_window([100, 90], 89) and not alerts_engine.lowest_in_window([100, 90], 90)
    assert not alerts_engine.lowest_in_window([100], 1)                      # one earlier price is not a history


@scenario
async def test_no_email_without_a_verified_account_address(ctx):
    ctx.enable_email()
    pid = await ctx.product()
    unverified = await account(ctx, "unverified@example.com", verified=False)
    a1 = await alert(ctx, pid, unverified)
    a2 = await alert(ctx, pid, "a-browser-id-from-before-accounts", user_email="typed@example.com")
    out = await alerts_engine.check_alerts(ctx.db, pid, 850.0)
    assert out == {"triggered": 2, "emailed": 0, "failed": 0} and ctx.outbox == []
    for aid in (a1, a2):
        a = await ctx.db.alerts.find_one({"_id": aid})
        assert a["triggered"] is True and a["notified"] is False and a["notify_error"] == "no verified address"
    # and it is not retried for ever
    await alerts_engine.check_alerts(ctx.db, pid, 840.0)
    assert ctx.outbox == []


@scenario
async def test_failed_send_is_retried_then_given_up(ctx):
    ctx.enable_email(fail=True)
    pid = await ctx.product()
    aid = await alert(ctx, pid, await account(ctx))
    for _ in range(5):
        await alerts_engine.check_alerts(ctx.db, pid, 850.0)
    a = await ctx.db.alerts.find_one({"_id": aid})
    assert a["triggered"] and not a["notified"] and a["notify_attempts"] == 3 and a["notify_error"] == "send failed"
    assert a["notify_claim"] is None                                        # a failed send gives the claim back


# ── the duplicate-email race ──────────────────────────────────────────────────
@scenario
async def test_concurrent_price_checks_send_one_email(ctx):
    ctx.enable_email()
    ctx.send_delay = 0.05                                                   # hold the "SMTP conversation" open so the checks overlap
    pid = await ctx.product()
    uid = await account(ctx)
    aid = await alert(ctx, pid, uid)
    results = await asyncio.gather(*[alerts_engine.check_alerts(ctx.db, pid, 850.0) for _ in range(8)])
    assert len(ctx.outbox) == 1, [m["Subject"] for m in ctx.outbox]
    assert sum(r["emailed"] for r in results) == 1 and sum(r["triggered"] for r in results) == 1
    a = await ctx.db.alerts.find_one({"_id": aid})
    assert a["notified"] is True and a["notify_claim"] is None
    # later checks at the same price stay silent
    await alerts_engine.check_alerts(ctx.db, pid, 840.0)
    assert len(ctx.outbox) == 1


@scenario
async def test_search_refresh_and_tracker_together_send_one_email(ctx):
    """The original race: a live search and a tracker run see the same price drop at the same moment."""
    from routers import search
    ctx.enable_email()
    ctx.send_delay = 0.05
    fx = ctx.enable_fixture()
    fx.put(offer(price=850.0))
    pid = await ctx.product(name="Test Phone")
    await alert(ctx, pid, await account(ctx))
    hit = {"title": "Test Phone", "price": 850.0, "source": "amazon", "asin": "B0TEST0001"}
    await asyncio.gather(
        tracker.run_once(ctx.db, ctx.registry, trigger="a"),
        search._persist_products([hit]),
        search._persist_products([hit]),
        tracker.run_once(ctx.db, ctx.registry, trigger="b"),
    )
    assert len(ctx.outbox) == 1


@scenario
async def test_a_stale_claim_is_taken_over(ctx):
    ctx.enable_email()
    pid = await ctx.product()
    uid = await account(ctx)
    fresh = await alert(ctx, pid, uid, triggered=True, notify_claim=datetime.utcnow())
    stale = await alert(ctx, pid, uid, triggered=True, notify_claim=datetime.utcnow() - timedelta(hours=1))
    await alerts_engine.check_alerts(ctx.db, pid, 850.0)
    assert len(ctx.outbox) == 1
    assert (await ctx.db.alerts.find_one({"_id": stale}))["notified"] is True
    assert (await ctx.db.alerts.find_one({"_id": fresh}))["notified"] is False   # someone is still sending that one


@scenario
async def test_record_offer_creates_then_updates(ctx):
    res = await catalog.record_offer(ctx.db, offer(price=500.0, image_url="https://img/x.jpg"), track=True, now=NOW)
    assert res["created"] and res["price_changed"] is False
    again = await catalog.record_offer(ctx.db, offer(price=450.0), now=NOW + timedelta(days=1))
    assert again["product_id"] == res["product_id"] and again["price_changed"] and not again["created"]
    up = await catalog.record_offer(ctx.db, offer(price=None, in_stock=False), now=NOW + timedelta(days=2))
    p = await ctx.db.products.find_one({"_id": ObjectId(res["product_id"])})
    assert (p["current_price"], p["lowest_price"], p["highest_price"], p["in_stock"], p["tracked"]) == (450.0, 450.0, 500.0, False, True)
    assert p["seller_prices"] == [{"seller_name": "Amazon", "price": 450.0, "in_stock": False, "url": "https://www.amazon.in/dp/B0TEST0001"}]
    assert await ctx.db.price_history.count_documents({"product_id": res["product_id"]}) == 2   # no point without a price
    assert up["price_changed"] is False
    assert await ctx.db.products.count_documents({}) == 1
    with pytest.raises(ValueError):
        await catalog.record_offer(ctx.db, offer(store_id="B0NOPRICE1", price=None))


def test_provider_error_is_an_exception():
    assert issubclass(ProviderError, Exception)
