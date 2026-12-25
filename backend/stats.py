"""
Queries behind the home page and the deals feed. Every number here is counted
or computed from the database at request time; nothing is a fixed claim.
"""
from datetime import datetime, timedelta
from typing import Optional

from bson import ObjectId

import guidance

CARD_FIELDS = ("name", "brand", "category", "image_url", "current_price", "lowest_price", "highest_price",
               "store", "in_stock", "last_checked_at", "updated_at", "avg_rating", "review_count")


def card(product: dict) -> dict:
    out = {k: product.get(k) for k in CARD_FIELDS}
    out["_id"] = str(product["_id"])
    return out


async def counts(db) -> dict:
    """Live counts for the home page. All zero on an empty database (the page then shows none)."""
    return {
        "products_tracked": await db.products.count_documents({"tracked": True}),
        "products_recorded": await db.products.count_documents({}),
        "prices_recorded": await db.price_history.count_documents({}),
        "alerts_watching": await db.alerts.count_documents({"triggered": False}),
        "alert_emails_sent": await db.alerts.count_documents({"notified": True}),
    }


async def _products_by_id(db, ids) -> dict:
    oids = [ObjectId(i) for i in ids if ObjectId.is_valid(str(i))]
    if not oids:
        return {}
    return {str(p["_id"]): p async for p in db.products.find({"_id": {"$in": oids}})}


async def most_tracked(db, limit: int = 8) -> list:
    """Products on the most watchlists and alerts, most first."""
    tally = {}
    for coll, match in ((db.user_items, {"kind": "saved", "product_id": {"$ne": None}}), (db.alerts, {})):
        rows = await coll.aggregate([
            {"$match": match},
            {"$group": {"_id": {"p": "$product_id", "u": "$user_id"}}},      # one vote per account and source
            {"$group": {"_id": "$_id.p", "n": {"$sum": 1}}},
        ]).to_list(5000)
        for r in rows:
            if r["_id"]:
                tally[r["_id"]] = tally.get(r["_id"], 0) + r["n"]
    ranked = sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))[:limit * 2]
    products = await _products_by_id(db, [pid for pid, _ in ranked])
    out = []
    for pid, n in ranked:
        if pid in products:
            out.append({**card(products[pid]), "watchers": n})
    return out[:limit]


async def biggest_drops(db, days: int = 30, limit: int = 8, now: Optional[datetime] = None) -> list:
    """
    Products whose latest recorded price is furthest below the highest price
    recorded for the same store in the window. Needs at least two recorded prices.
    """
    now = now or datetime.utcnow()
    rows = await db.price_history.aggregate([
        {"$match": {"timestamp": {"$gte": now - timedelta(days=days), "$lte": now}}},
        {"$sort": {"timestamp": 1, "_id": 1}},
        {"$group": {"_id": {"p": "$product_id", "s": "$seller_id"}, "high": {"$max": "$price"},
                    "last": {"$last": "$price"}, "last_at": {"$last": "$timestamp"}, "n": {"$sum": 1}}},
        {"$match": {"n": {"$gte": 2}}},
    ]).to_list(20000)
    best = {}
    for r in rows:
        high, last = r.get("high") or 0, r.get("last") or 0
        if high <= 0 or last <= 0 or last >= high:
            continue
        drop = (high - last) / high
        pid = r["_id"]["p"]
        if pid not in best or drop > best[pid]["drop"]:
            best[pid] = {"drop": drop, "was": high, "now": last, "store": r["_id"]["s"], "at": r["last_at"], "points": r["n"]}
    ranked = sorted(best.items(), key=lambda kv: (-kv[1]["drop"], kv[0]))[:limit * 2]
    products = await _products_by_id(db, [pid for pid, _ in ranked])
    out = []
    for pid, d in ranked:
        p = products.get(pid)
        # only when the record still stands at that price: a drop that has since reversed is not a deal
        if not p or p.get("current_price") is None or p["current_price"] > d["now"]:
            continue
        out.append({**card(p), "drop_pct": round(d["drop"] * 100, 1), "was_price": d["was"],
                    "drop_store": d["store"], "drop_at": d["at"], "window_days": days, "points": d["points"]})
    return out[:limit]


async def history_points(db, product_id: str, days: int = 365, now: Optional[datetime] = None) -> list:
    now = now or datetime.utcnow()
    cursor = db.price_history.find({"product_id": product_id, "timestamp": {"$gte": now - timedelta(days=days)}})
    return [(h["timestamp"], h.get("price")) for h in await cursor.to_list(20000)]


async def deals(db, days: int = 30, limit: int = 24, now: Optional[datetime] = None) -> list:
    """The drops feed with a history-based score (a heuristic; None when history is too thin)."""
    now = now or datetime.utcnow()
    out = await biggest_drops(db, days, limit, now)
    for d in out:
        g = guidance.compute(await history_points(db, d["_id"], 365, now), now)
        d["deal_score"] = guidance.deal_score(g)
        d["verdict"] = g.get("verdict") if g.get("enough") else None
    return out
