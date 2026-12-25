import csv
import io
import logging

from fastapi import APIRouter, Header, HTTPException, Query, Response
from typing import Optional
from bson import ObjectId
from datetime import datetime, timedelta
from database import require_db
from models.schemas import PriceHistoryCreate
import auth
import guidance
import stats
from alerts_engine import check_alerts, price_reaches_target  # noqa: F401  (price_reaches_target is re-exported)

router = APIRouter()
logger = logging.getLogger(__name__)

def fix_id(doc):
    if doc and "_id" in doc:
        doc["_id"] = str(doc["_id"])
    return doc


@router.get("/{product_id}")
async def get_price_history(
    product_id: str,
    seller_id: Optional[str] = None,
    days: int = Query(30, ge=1, le=365),
):
    db = require_db()
    since = datetime.utcnow() - timedelta(days=days)
    query = {"product_id": product_id, "timestamp": {"$gte": since}}
    if seller_id:
        query["seller_id"] = seller_id

    cursor = db.price_history.find(query).sort("timestamp", 1)
    history = [fix_id(h) async for h in cursor]
    return {"product_id": product_id, "days": days, "data": history}


@router.get("/{product_id}/analytics")
async def get_price_analytics(product_id: str, days: int = 30):
    """Return min/max/avg and % change over the period."""
    db = require_db()
    since = datetime.utcnow() - timedelta(days=days)

    pipeline = [
        {"$match": {"product_id": product_id, "timestamp": {"$gte": since}}},
        # $first and $last only mean oldest and newest when the rows arrive in time order
        {"$sort": {"timestamp": 1, "_id": 1}},
        {"$group": {
            "_id": None,
            "min_price": {"$min": "$price"},
            "max_price": {"$max": "$price"},
            "avg_price": {"$avg": "$price"},
            "count":     {"$sum": 1},
            "first":     {"$first": "$price"},
            "last":      {"$last": "$price"},
        }}
    ]
    result = await db.price_history.aggregate(pipeline).to_list(1)
    if not result:
        raise HTTPException(404, "No price history found")

    stats = result[0]
    stats.pop("_id", None)
    first, last = stats.get("first", 0), stats.get("last", 0)
    stats["price_change_pct"] = round(((last - first) / first) * 100, 2) if first else 0
    return stats


@router.get("/{product_id}/guidance")
async def get_guidance(product_id: str):
    """
    Where today's recorded price sits in its 30 and 90-day range and how long
    since it was this low. {"enough": false, "reason": ...} when the record is too thin.
    """
    db = require_db()
    return guidance.compute(await stats.history_points(db, product_id, 365))


@router.get("/{product_id}/export.csv")
async def export_history(product_id: str, days: int = Query(365, ge=1, le=365)):
    """The recorded prices of one product as a CSV download."""
    db = require_db()
    since = datetime.utcnow() - timedelta(days=days)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["recorded_at_utc", "store", "price_inr", "in_stock"])
    cursor = db.price_history.find({"product_id": product_id, "timestamp": {"$gte": since}}).sort("timestamp", 1)
    async for h in cursor:
        writer.writerow([h["timestamp"].strftime("%Y-%m-%dT%H:%M:%SZ"), h.get("seller_name") or h.get("seller_id") or "",
                         h.get("price"), "" if h.get("in_stock") is None else ("yes" if h["in_stock"] else "no")])
    return Response(out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="smartbuyr-prices-{product_id[:24]}.csv"'})


@router.post("/", status_code=201)
async def add_price_point(data: PriceHistoryCreate, x_admin_token: Optional[str] = Header(None)):
    """Add a price by hand. Owner only (X-Admin-Token): a public write here could fake a price drop."""
    db = require_db()
    auth.require_admin(x_admin_token)
    doc = data.dict()
    doc["timestamp"] = datetime.utcnow()
    result = await db.price_history.insert_one(doc)

    # Update product min/max/current price
    product = await db.products.find_one({"_id": ObjectId(data.product_id)}) if ObjectId.is_valid(data.product_id) else None
    if product:
        update = {"current_price": data.price, "updated_at": datetime.utcnow()}
        if data.price < product.get("lowest_price", data.price):
            update["lowest_price"] = data.price
        if data.price > product.get("highest_price", data.price):
            update["highest_price"] = data.price
        await db.products.update_one({"_id": ObjectId(data.product_id)}, {"$set": update})

        # Check and trigger alerts
        await _check_alerts(db, data.product_id, data.price, prev_price=product.get("current_price"))

    return {"id": str(result.inserted_id), "message": "Price point added"}


async def _check_alerts(db, product_id: str, new_price: float, **context):
    """Mark the alerts this price fires and email their owners. See alerts_engine.check_alerts."""
    return await check_alerts(db, product_id, new_price, **context)
