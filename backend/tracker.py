"""
The scheduled price tracker: re-checks every tracked product that is due,
writes price history and fires alerts.

  * one run at a time: a lock document in MongoDB, taken atomically, with an
    expiry so a crashed run cannot hold it for ever
  * per-source rate limiting: the registry spaces the calls to each source
  * backoff: a product that fails waits longer each time; a source that fails
    several times in a row is left alone for the rest of the run, and for a
    growing interval afterwards

Entry points: `python worker.py` (a long-running process) and
GET /api/cron/track (called by a scheduler, protected by CRON_SECRET).
"""
import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import Optional

from pymongo.errors import DuplicateKeyError

import catalog
from config import env_int
from providers import ProviderError, RateLimited, backoff_seconds, registry as default_registry

logger = logging.getLogger(__name__)

LOCK_ID = "price-tracker"
SOURCE_FAILURES_BEFORE_SKIP = 3


def settings() -> dict:
    return {
        "interval": timedelta(minutes=max(5, env_int("TRACKER_INTERVAL_MINUTES", 360))),
        "batch": max(1, env_int("TRACKER_BATCH_SIZE", 50)),
        "lock_ttl": max(30, env_int("TRACKER_LOCK_SECONDS", 900)),
        "retry_base": max(60, env_int("TRACKER_RETRY_BASE_SECONDS", 900)),
        "retry_max": max(600, env_int("TRACKER_RETRY_MAX_SECONDS", 86400)),
    }


async def acquire_lock(db, owner: str, ttl_seconds: int, now: Optional[datetime] = None) -> bool:
    """
    Take the lock if it is free or expired. The filter only matches a free lock,
    so when it is held the upsert tries to insert a second document with the
    same _id and MongoDB refuses: that refusal is the "someone else has it".
    """
    now = now or datetime.utcnow()
    try:
        res = await db.locks.update_one(
            {"_id": LOCK_ID, "$or": [{"locked_until": None}, {"locked_until": {"$lte": now}}]},
            {"$set": {"owner": owner, "locked_at": now, "locked_until": now + timedelta(seconds=ttl_seconds)}},
            upsert=True)
    except DuplicateKeyError:
        return False
    return bool(res.modified_count or res.upserted_id is not None)


async def release_lock(db, owner: str):
    await db.locks.update_one({"_id": LOCK_ID, "owner": owner}, {"$set": {"locked_until": None}})


async def due_products(db, now: datetime, limit: int) -> list:
    query = {"tracked": True, "store_id": {"$nin": [None, ""]},
             "$or": [{"next_check_at": None}, {"next_check_at": {"$lte": now}}]}
    return await db.products.find(query).sort("next_check_at", 1).limit(limit).to_list(limit)


async def run_once(db, registry=None, *, trigger: str = "manual", now: Optional[datetime] = None,
                   budget_seconds: Optional[float] = None, force: bool = False) -> dict:
    """
    One pass over the products that are due. Returns the run record (also
    stored in tracker_runs). When another run holds the lock, returns
    {"status": "skipped"} and does nothing.
    """
    registry = registry or default_registry
    cfg = settings()
    clock = now or datetime.utcnow()
    owner = uuid.uuid4().hex
    if not await acquire_lock(db, owner, cfg["lock_ttl"], clock):
        logger.info("tracker: another run holds the lock; skipping")
        return {"status": "skipped", "reason": "another run is in progress", "trigger": trigger, "started_at": clock}

    run = {"trigger": trigger, "started_at": clock, "finished_at": None, "status": "running",
           "checked": 0, "updated": 0, "unchanged": 0, "failed": 0, "skipped": 0,
           "alerts_triggered": 0, "alerts_emailed": 0, "errors": []}
    started = time.monotonic()
    try:
        inserted = await db.tracker_runs.insert_one(dict(run))
        await registry.load_status(db)
        products = await due_products(db, clock if not force else clock + timedelta(days=3650), cfg["batch"])
        failures_in_a_row = {}
        # A source that was already backing off when the run began is left alone. One that fails
        # during the run gets SOURCE_FAILURES_BEFORE_SKIP tries, so a single error does not cost
        # every other product its check.
        resting = {p.name for p in registry.all() if registry.backing_off(p, clock)} if not force else set()
        for product in products:
            if budget_seconds is not None and time.monotonic() - started > budget_seconds:
                run["errors"].append({"error": "time budget reached; the rest waits for the next run"})
                break
            store, store_id = product.get("store"), product.get("store_id")
            chain = registry.for_store(store)
            provider = chain[0] if chain else None
            if provider is None:
                run["skipped"] += 1
                continue
            if failures_in_a_row.get(provider.name, 0) >= SOURCE_FAILURES_BEFORE_SKIP or provider.name in resting:
                run["skipped"] += 1
                continue
            run["checked"] += 1
            try:
                offer = await registry.lookup(store, store_id, db=db, throttle=True)
                if offer is None:
                    raise ProviderError("the source does not list this product")
                res = await catalog.record_offer(db, offer, source=provider.kind, now=now, existing=product)
                await db.products.update_one({"_id": product["_id"]}, {"$set": {
                    "next_check_at": clock + cfg["interval"], "fail_count": 0, "last_error": None}})
                run["updated" if res["price_changed"] else "unchanged"] += 1
                run["alerts_triggered"] += res["alerts"]["triggered"]
                run["alerts_emailed"] += res["alerts"]["emailed"]
                failures_in_a_row[provider.name] = 0
            except Exception as e:
                fails = int(product.get("fail_count") or 0) + 1
                wait = backoff_seconds(fails, cfg["retry_base"], cfg["retry_max"])
                if isinstance(e, RateLimited) and e.retry_after:
                    wait = max(wait, int(e.retry_after))
                await db.products.update_one({"_id": product["_id"]}, {"$set": {
                    "fail_count": fails, "last_error": str(e)[:200], "last_checked_at": clock,
                    "next_check_at": clock + timedelta(seconds=wait)}})
                run["failed"] += 1
                if len(run["errors"]) < 20:
                    run["errors"].append({"product_id": str(product["_id"]), "source": provider.name, "error": str(e)[:200]})
                failures_in_a_row[provider.name] = failures_in_a_row.get(provider.name, 0) + 1
                logger.warning("tracker: %s %s failed (%s); retry in %ss", store, store_id, e, wait)
        run["status"] = "ok" if not run["failed"] else ("partial" if run["checked"] > run["failed"] else "failed")
        run["finished_at"] = datetime.utcnow() if now is None else clock
        run["seconds"] = round(time.monotonic() - started, 2)
        await db.tracker_runs.update_one({"_id": inserted.inserted_id}, {"$set": run})
        logger.info("tracker run finished", extra={"tracker": {k: run[k] for k in
                    ("trigger", "status", "checked", "updated", "failed", "skipped", "alerts_emailed")}})
    finally:
        await release_lock(db, owner)
    return run


async def status(db, now: Optional[datetime] = None) -> dict:
    """Last run, next run and recent failures, for the admin view."""
    now = now or datetime.utcnow()
    runs = await db.tracker_runs.find({}).sort("started_at", -1).limit(10).to_list(10)
    for r in runs:
        r["_id"] = str(r["_id"])
    tracked = await db.products.count_documents({"tracked": True})
    nxt = await db.products.find({"tracked": True, "store_id": {"$nin": [None, ""]}}) \
        .sort("next_check_at", 1).limit(1).to_list(1)
    failing = await db.products.find({"tracked": True, "fail_count": {"$gt": 0}}) \
        .sort("fail_count", -1).limit(20).to_list(20)
    lock = await db.locks.find_one({"_id": LOCK_ID})
    next_due = None
    if nxt:
        next_due = nxt[0].get("next_check_at") or now      # never checked means due now
    return {
        "tracked_products": tracked,
        "last_run": runs[0] if runs else None,
        "recent_runs": runs,
        "next_product_due_at": next_due,
        "running": bool(lock and lock.get("locked_until") and lock["locked_until"] > now),
        "interval_minutes": int(settings()["interval"].total_seconds() // 60),
        "failing_products": [{"_id": str(p["_id"]), "name": p.get("name"), "store": p.get("store"),
                              "fail_count": p.get("fail_count"), "last_error": p.get("last_error"),
                              "next_check_at": p.get("next_check_at")} for p in failing],
    }
