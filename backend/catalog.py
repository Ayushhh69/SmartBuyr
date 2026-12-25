"""
Writing what a price source returned into the catalogue: the product record,
one price-history point, and the alert check. The tracker, "paste a link" and
the browser extension all go through record_offer().
"""
import re
from datetime import datetime
from typing import Optional

from alerts_engine import check_alerts
from providers.base import STORE_NAMES, Offer


def public_product(doc: dict) -> dict:
    if doc and "_id" in doc:
        doc["_id"] = str(doc["_id"])
    return doc


async def find_by_store_id(db, store: str, store_id: str) -> Optional[dict]:
    if not store or not store_id:
        return None
    return await db.products.find_one({"store": store, "store_id": store_id.upper()})


async def record_offer(db, offer: Offer, *, source: str = "api", track: Optional[bool] = None,
                       now: Optional[datetime] = None, existing: Optional[dict] = None) -> dict:
    """
    Upsert the product for this offer, add a history point and run the alerts.
    Returns {"product_id", "created", "price_changed", "alerts"}.
    `now` lets tests (and the fixture replay) write backdated points.
    """
    now = now or datetime.utcnow()
    seller = STORE_NAMES.get(offer.store, offer.store.title())
    store_id = (offer.store_id or "").upper() or None
    product = existing or await find_by_store_id(db, offer.store, store_id)
    price = offer.price
    entry = {"seller_name": seller, "price": price, "in_stock": offer.in_stock, "url": offer.url or ""}
    created = False

    if product is None:
        if price is None:
            raise ValueError("The store shows no price for this product, so there is nothing to track yet.")
        doc = {
            "name": offer.title, "description": f"Found on {seller}", "category": "Uncategorised",
            "brand": offer.title.split()[0] if offer.title else "Unknown",
            "image_url": offer.image_url, "current_price": price, "lowest_price": price, "highest_price": price,
            "avg_rating": offer.rating or 0.0, "review_count": offer.review_count or 0,
            "seller_prices": [entry], "tags": [offer.store],
            "store": offer.store, "store_id": store_id, "url": offer.url or "", "in_stock": offer.in_stock,
            "original_price": offer.original_price,
            "tracked": bool(track), "fail_count": 0, "last_checked_at": now, "next_check_at": None,
            "created_at": now, "updated_at": now,
        }
        result = await db.products.insert_one(doc)
        pid, prev_price, prev_stock, created = str(result.inserted_id), None, None, True
    else:
        pid = str(product["_id"])
        prev_price, prev_stock = product.get("current_price"), product.get("in_stock")
        update = {"updated_at": now, "last_checked_at": now, "in_stock": offer.in_stock, "fail_count": 0}
        if track:
            update["tracked"] = True
        if offer.url and not product.get("url"):
            update["url"] = offer.url
        if offer.image_url and not product.get("image_url"):
            update["image_url"] = offer.image_url
        if not product.get("store") and store_id:
            update.update(store=offer.store, store_id=store_id)
        if price is not None:
            update["current_price"] = price
            update["original_price"] = offer.original_price
            if price < product.get("lowest_price", price):
                update["lowest_price"] = price
            if price > product.get("highest_price", price):
                update["highest_price"] = price
        await db.products.update_one({"_id": product["_id"]}, {"$set": update})
        # keep the seller row in step, adding it when this store was not listed yet
        sellers = [s for s in product.get("seller_prices") or [] if s.get("seller_name") != seller]
        old = next((s for s in product.get("seller_prices") or [] if s.get("seller_name") == seller), None)
        if price is None and old:
            entry["price"] = old.get("price")
        if entry["price"] is not None:
            if not entry["url"] and old:
                entry["url"] = old.get("url") or ""
            await db.products.update_one({"_id": product["_id"]}, {"$set": {"seller_prices": sellers + [entry]}})

    if price is not None:
        await db.price_history.insert_one({
            "product_id": pid, "seller_id": offer.store, "seller_name": seller, "price": price,
            "in_stock": offer.in_stock, "timestamp": now, "source": source,
        })
    alerts = {"triggered": 0, "emailed": 0, "failed": 0}
    if not created:
        alerts = await check_alerts(db, pid, price, prev_price=prev_price, in_stock=offer.in_stock,
                                    prev_in_stock=prev_stock, at=now)
    return {"product_id": pid, "created": created, "alerts": alerts,
            "price_changed": prev_price is not None and price is not None and price != prev_price}


def title_regex(title: str) -> dict:
    """The title match the live search has always used to find a product again."""
    return {"$regex": re.escape(title[:40]), "$options": "i"}
