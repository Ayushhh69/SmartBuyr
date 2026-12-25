"""Public, read-only endpoints for the whole site: config, health, home page, deals."""
from datetime import datetime
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Query, Response

import auth
import database
import notifier
import stats
from config import app_url, fixture_enabled
from providers import registry
from ratelimit import limit
from routers.auth import google_enabled
from routers.track import affiliate_tag

router = APIRouter()


@router.get("/health")
async def health():
    """Liveness plus whether the database answers. Always 200 so a probe can read the body."""
    db = database.get_db()
    ok = False
    if db is not None:
        try:
            await database.client.admin.command("ping")
            ok = True
        except Exception:
            ok = False
    return {"status": "ok" if ok else "degraded", "database": ok, "time": datetime.utcnow()}


@router.get("/config")
async def site_config():
    """What this deployment can do, so the UI never promises something that is switched off."""
    return {
        "database": database.get_db() is not None,
        "email": notifier.email_configured(),
        "sign_in": {"email": auth.auth_available() and notifier.email_configured(), "google": google_enabled()},
        "affiliate": {"amazon": bool(affiliate_tag("amazon")), "flipkart": bool(affiliate_tag("flipkart"))},
        "fixture_data": fixture_enabled(),
        "sources": [{"name": s["name"], "label": s["label"], "kind": s["kind"], "stores": s["stores"],
                     "configured": s["configured"], "in_use_for": s["in_use_for"], "last_result": s["last_result"],
                     "last_attempt_at": s["last_attempt_at"], "last_ok_at": s["last_ok_at"]}
                    for s in registry.describe()],
    }


@router.get("/sources")
async def sources():
    """Per price source: is it configured, and did its last fetch work."""
    await registry.load_status(database.get_db())
    return {"sources": [{k: v for k, v in s.items() if k != "last_error"} for s in registry.describe()]}


@router.get("/home", dependencies=[Depends(limit("home", 120, 60))])
async def home():
    db = database.require_db()
    return {"counts": await stats.counts(db), "most_tracked": await stats.most_tracked(db, 8),
            "biggest_drops": await stats.biggest_drops(db, 30, 8)}


@router.get("/deals", dependencies=[Depends(limit("deals", 60, 60))])
async def deals(days: int = Query(30, ge=7, le=90), limit_: int = Query(24, ge=1, le=48, alias="limit")):
    db = database.require_db()
    return {"days": days, "deals": await stats.deals(db, days, limit_),
            "score_note": "The score places today's price in the product's own recorded range (100 = the lowest recorded). "
                          "It is a rule of thumb, not a prediction."}


@router.get("/deals.rss", dependencies=[Depends(limit("deals", 60, 60))])
async def deals_rss():
    """The drops feed as RSS 2.0, for feed readers."""
    db = database.require_db()
    base = app_url()
    items = []
    for d in await stats.deals(db, 30, 24):
        link = f"{base}/?view=product&pid={d['_id']}"
        title = f"{d['name']}: Rs. {d['current_price']:,.0f}, down {d['drop_pct']}% (recorded high Rs. {d['was_price']:,.0f})"
        when = d["drop_at"].strftime("%a, %d %b %Y %H:%M:%S +0000") if d.get("drop_at") else ""
        items.append(f"<item><title>{escape(title)}</title><link>{escape(link)}</link>"
                     f"<guid isPermaLink=\"false\">{d['_id']}-{d['current_price']:.0f}</guid>"
                     f"<pubDate>{when}</pubDate>"
                     f"<description>{escape('Recorded by SmartBuyr over the last 30 days. Check the store before you buy.')}</description></item>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
           f"<title>SmartBuyr price drops</title><link>{escape(base + '/?view=deals')}</link>"
           "<description>The biggest recorded price drops on tracked Amazon.in and Flipkart products</description>"
           + "".join(items) + "</channel></rss>")
    return Response(xml, media_type="application/rss+xml")
