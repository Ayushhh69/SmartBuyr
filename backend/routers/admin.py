"""The owner's views (X-Admin-Token) and the cron entry point (CRON_SECRET)."""
import hmac
from datetime import datetime, timedelta
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Header, HTTPException, Query

import auth
import database
import notifier
import stats
import tracker
from config import env, on_vercel
from providers import registry

router = APIRouter()


@router.get("/admin/status")
async def admin_status(x_admin_token: Optional[str] = Header(None)):
    """Price sources, the tracker's last and next run, and failures."""
    db = database.require_db()
    auth.require_admin(x_admin_token)
    await registry.load_status(db)
    t = await tracker.status(db)
    return {
        "time": datetime.utcnow(),
        "sources": registry.describe(),
        "tracker": t,
        "schedule": {
            "cron_endpoint": "enabled" if env("CRON_SECRET") else "disabled (CRON_SECRET is not set)",
            "mode": "Vercel cron calls GET /api/cron/track on the schedule in vercel.json" if on_vercel()
                    else "run `python worker.py`, or call GET /api/cron/track from a scheduler",
        },
        "email_configured": notifier.email_configured(),
        "counts": await stats.counts(db),
    }


@router.get("/admin/clicks")
async def admin_clicks(days: int = Query(30, ge=1, le=365), x_admin_token: Optional[str] = Header(None)):
    """Outbound store clicks by store and by product."""
    db = database.require_db()
    auth.require_admin(x_admin_token)
    since = datetime.utcnow() - timedelta(days=days)
    by_store = await db.clicks.aggregate([
        {"$match": {"at": {"$gte": since}}},
        {"$group": {"_id": "$store", "clicks": {"$sum": 1}, "with_affiliate_tag": {"$sum": {"$cond": ["$affiliate", 1, 0]}}}},
        {"$sort": {"clicks": -1}},
    ]).to_list(20)
    by_product = await db.clicks.aggregate([
        {"$match": {"at": {"$gte": since}, "product_id": {"$ne": None}}},
        {"$group": {"_id": {"p": "$product_id", "s": "$store"}, "clicks": {"$sum": 1}, "last": {"$max": "$at"}}},
        {"$sort": {"clicks": -1, "last": -1}}, {"$limit": 50},
    ]).to_list(50)
    names = {}
    ids = [ObjectId(r["_id"]["p"]) for r in by_product if ObjectId.is_valid(str(r["_id"]["p"]))]
    if ids:
        async for p in db.products.find({"_id": {"$in": ids}}, {"name": 1}):
            names[str(p["_id"])] = p.get("name")
    return {
        "days": days,
        "total": sum(r["clicks"] for r in by_store),
        "by_store": [{"store": r["_id"], "clicks": r["clicks"], "with_affiliate_tag": r["with_affiliate_tag"]} for r in by_store],
        "by_product": [{"product_id": r["_id"]["p"], "store": r["_id"]["s"], "name": names.get(r["_id"]["p"]),
                        "clicks": r["clicks"], "last_click_at": r["last"]} for r in by_product],
    }


def _cron_ok(authorization: Optional[str]) -> bool:
    secret = env("CRON_SECRET")
    if not secret or not authorization:
        return False
    return hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode())


@router.get("/cron/track")
async def cron_track(authorization: Optional[str] = Header(None)):
    """
    One tracker pass, for a scheduler. Vercel Cron calls this with
    "Authorization: Bearer <CRON_SECRET>"; any other caller must send the same.
    Safe to call twice: the second call finds the lock held and does nothing.
    """
    if not env("CRON_SECRET"):
        raise HTTPException(503, "Cron endpoint disabled: CRON_SECRET is not set")
    if not _cron_ok(authorization):
        raise HTTPException(401, "Invalid or missing cron secret")
    db = database.require_db()
    # stay inside a serverless function's time limit; what is left waits for the next call
    run = await tracker.run_once(db, trigger="cron", budget_seconds=float(env("TRACKER_BUDGET_SECONDS") or 50))
    run.pop("_id", None)
    return run
