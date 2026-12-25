"""
/api/search  — Live search across Amazon.in and Flipkart.com
─────────────────────────────────────────────────────────────
Runs both scrapers concurrently via asyncio + ThreadPoolExecutor,
merges and deduplicates results, and caches them in MongoDB so the
same query doesn't hit the sites again for 30 minutes.
"""

import asyncio
import hashlib
import hmac
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from database import get_db, require_db
from providers import ProviderNotConfigured, offer_from_result, registry
from ratelimit import limit
from scrapers.amazon import search_amazon
from scrapers.flipkart import search_flipkart
from routers.price_history import _check_alerts

router = APIRouter()
logger = logging.getLogger(__name__)

# Shared thread pool — keeps scraping off the async event loop
_executor = ThreadPoolExecutor(max_workers=4)

CACHE_TTL_MINUTES = 30  # How long to reuse cached results


# ── Helpers ───────────────────────────────────────────────────────────────────
def _cache_key(query: str) -> str:
    return hashlib.md5(query.lower().strip().encode()).hexdigest()


async def _get_cache(query: str) -> Optional[list]:
    db = get_db()
    if db is None:
        return None
    try:
        key = _cache_key(query)
        doc = await db.search_cache.find_one({"_id": key})
        if not doc:
            return None
        age = datetime.utcnow() - doc["cached_at"]
        if age > timedelta(minutes=CACHE_TTL_MINUTES):
            await db.search_cache.delete_one({"_id": key})
            return None
        return doc["results"]
    except Exception:
        return None


async def _set_cache(query: str, results: list):
    db = get_db()
    if db is None:
        return
    try:
        key = _cache_key(query)
        await db.search_cache.replace_one(
            {"_id": key},
            {"_id": key, "query": query, "results": results, "cached_at": datetime.utcnow()},
            upsert=True,
        )
    except Exception as e:
        logger.debug(f"Cache save error: {e}")


async def _run_in_executor(fn, *args):
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, fn, *args)


def _merge_results(amazon: list, flipkart: list) -> list:
    """
    Interleave Amazon and Flipkart results so users see both sources
    side-by-side rather than all of one then all of another.
    """
    merged = []
    max_len = max(len(amazon), len(flipkart))
    for i in range(max_len):
        if i < len(amazon):
            merged.append(amazon[i])
        if i < len(flipkart):
            merged.append(flipkart[i])
    return merged


# ── Routes ────────────────────────────────────────────────────────────────────
async def _store_search(store: str, q: str, max_results: int) -> list:
    """
    One store's results from its best configured price source. The page
    scrapers are called through this module's own names, as before; a store
    API, the generic provider or the test fixture go through the registry.
    """
    chain = registry.for_store(store)
    if not chain:
        raise ProviderNotConfigured(f"no price source is configured for {store}")
    provider = chain[0]
    if provider.kind != "scraper":
        return [o.to_result() for o in await registry.search(store, q, max_results, db=get_db())]
    fn = search_amazon if store == "amazon" else search_flipkart
    try:
        results = await _run_in_executor(fn, q, max_results)
    except Exception as e:
        registry.record(provider, "failed", f"{type(e).__name__}: {e}")
        await registry.save_status(get_db(), provider)
        raise
    registry.record(provider, "ok" if results else "empty")
    await registry.save_status(get_db(), provider)
    return results


@router.get("/", dependencies=[Depends(limit("search", 30, 60))])
async def live_search(
    q:           str   = Query(..., min_length=1, description="Search query"),
    max_results: int   = Query(10, ge=1, le=24),
    source:      str   = Query("all", description="amazon | flipkart | all"),
    use_cache:   bool  = Query(True, description="Use cached results if fresh"),
):
    """
    Search Amazon.in and/or Flipkart.com and return merged results.
    Results are cached in MongoDB for 30 minutes per query.
    """
    import re
    q = q.strip()
    if not q:
        raise HTTPException(400, "Query cannot be empty")

    # ── Handle URLs ────────────────────────────────────────────────────────────
    q_lower = q.lower()
    if "amazon" in q_lower and ("http://" in q_lower or "https://" in q_lower):
        m = re.search(r"/(?:dp|d|product)/([A-Z0-9]{10})", q)
        if not m:
            m = re.search(r"[?&]v?asin=([A-Z0-9]{10})", q_lower)
        if m:
            q = m.group(1)
            source = "amazon"
            
    elif "flipkart.com" in q_lower and ("http://" in q_lower or "https://" in q_lower):
        m = re.search(r"[?&]pid=([A-Z0-9]{16})", q)
        if m:
            q = m.group(1)
            source = "flipkart"

    # ── Cache hit ──────────────────────────────────────────────────────────────
    cache_key_full = f"{q}:{source}:{max_results}"
    if use_cache:
        cached = await _get_cache(cache_key_full)
        if cached is not None:
            return {
                "query":          q,
                "source":         source,
                "total":          len(cached),
                "amazon_count":   sum(1 for r in cached if r.get("source") == "amazon"),
                "flipkart_count": sum(1 for r in cached if r.get("source") == "flipkart"),
                "cached":         True,
                "results":        cached,
            }

    # ── Concurrent scrape ─────────────────────────────────────────────────────
    amazon_results, flipkart_results = [], []
    # Per-source outcome for the UI: ok | empty | failed | skipped
    source_status = {"amazon": "skipped", "flipkart": "skipped"}

    if source in ("amazon", "all"):
        amazon_task = _store_search("amazon", q, max_results)
    else:
        amazon_task = asyncio.sleep(0)  # no-op

    if source in ("flipkart", "all"):
        flipkart_task = _store_search("flipkart", q, max_results)
    else:
        flipkart_task = asyncio.sleep(0)

    results = await asyncio.gather(amazon_task, flipkart_task, return_exceptions=True)

    if source in ("amazon", "all") and not isinstance(results[0], Exception):
        amazon_results = results[0] or []
        source_status["amazon"] = "ok" if amazon_results else "empty"
    elif isinstance(results[0], ProviderNotConfigured):
        source_status["amazon"] = "not_configured"
    elif isinstance(results[0], Exception):
        logger.error(f"Amazon search failed: {results[0]}")
        source_status["amazon"] = "failed"

    if source in ("flipkart", "all") and not isinstance(results[1], Exception):
        flipkart_results = results[1] or []
        source_status["flipkart"] = "ok" if flipkart_results else "empty"
    elif isinstance(results[1], ProviderNotConfigured):
        source_status["flipkart"] = "not_configured"
    elif isinstance(results[1], Exception):
        logger.error(f"Flipkart search failed: {results[1]}")
        source_status["flipkart"] = "failed"

    merged = _merge_results(amazon_results, flipkart_results)

    # ── Save to cache ──────────────────────────────────────────────────────────
    if merged:
        await _set_cache(cache_key_full, merged)

    # ── Save new products to DB (background) ──────────────────────────────────
    asyncio.create_task(_persist_products(merged))

    return {
        "query":           q,
        "source":          source,
        "total":           len(merged),
        "amazon_count":    len(amazon_results),
        "flipkart_count":  len(flipkart_results),
        "source_status":   source_status,
        "cached":          False,
        "results":         merged,
    }


async def _persist_products(results: list):
    """
    Upsert scraped products into the products collection so they appear
    in the main catalogue and can have price history tracked.
    """
    db = get_db()
    if db is None:
        return
    for r in results:
        if not r.get("price"):
            continue
        try:
            existing = await db.products.find_one({
                "name": {"$regex": re.escape(r["title"][:40]), "$options": "i"}
            })
            price = r["price"]
            seller = "Amazon" if r["source"] == "amazon" else "Flipkart"
            seller_entry = {
                "seller_name": seller,
                "price":       price,
                "in_stock":    r.get("in_stock", True),
                "url":         r.get("product_url", ""),
            }

            if existing:
                # Update price history
                await db.price_history.insert_one({
                    "product_id":   str(existing["_id"]),
                    "seller_id":    r["source"],
                    "seller_name":  seller,
                    "price":        price,
                    "timestamp":    datetime.utcnow(),
                    "source":       "scraper",
                })
                # Update seller_prices array
                await db.products.update_one(
                    {"_id": existing["_id"], "seller_prices.seller_name": seller},
                    {"$set": {"seller_prices.$.price": price, "updated_at": datetime.utcnow()}}
                )
                # Keep current/lowest/highest in step, as add_price_point does
                update = {"current_price": price, "updated_at": datetime.utcnow()}
                if price < existing.get("lowest_price", price):
                    update["lowest_price"] = price
                if price > existing.get("highest_price", price):
                    update["highest_price"] = price
                await db.products.update_one({"_id": existing["_id"]}, {"$set": update})
                await _check_alerts(db, str(existing["_id"]), price, prev_price=existing.get("current_price"),
                                    in_stock=r.get("in_stock", True), prev_in_stock=existing.get("in_stock"))
            else:
                # Create new product
                doc = {
                    "name":          r["title"],
                    "description":   f"Found on {seller}",
                    "category":      "Uncategorised",
                    "brand":         r["title"].split()[0] if r["title"] else "Unknown",
                    "image_url":     r.get("image_url"),
                    "current_price": price,
                    "lowest_price":  price,
                    "highest_price": price,
                    "avg_rating":    r.get("rating") or 0.0,
                    "review_count":  r.get("review_count") or 0,
                    "seller_prices": [seller_entry],
                    "tags":          [r["source"]],
                    "store":         r["source"],
                    "store_id":      (offer_from_result(r).store_id or "").upper() or None,
                    "url":           r.get("product_url") or "",
                    "in_stock":      r.get("in_stock", True),
                    "tracked":       False,
                    "created_at":    datetime.utcnow(),
                    "updated_at":    datetime.utcnow(),
                }
                result = await db.products.insert_one(doc)
                # Seed price history, as create_product does
                await db.price_history.insert_one({
                    "product_id":   str(result.inserted_id),
                    "seller_id":    r["source"],
                    "seller_name":  seller,
                    "price":        price,
                    "timestamp":    datetime.utcnow(),
                    "source":       "scraper",
                })
        except Exception as e:
            logger.debug(f"Product persist error: {e}")


@router.get("/suggestions", dependencies=[Depends(limit("suggest", 120, 60))])
async def search_suggestions(q: str = Query(..., min_length=1)):
    """
    Return recent search queries from the cache for autocomplete.
    """
    db = get_db()
    if db is None:
        return {"suggestions": []}
    try:
        cursor = db.search_cache.find(
            {"query": {"$regex": f"^{re.escape(q)}", "$options": "i"}},
            {"query": 1}
        ).sort("cached_at", -1).limit(6)
        docs = [d["query"] async for d in cursor]
        return {"suggestions": docs}
    except Exception:
        return {"suggestions": []}


def _admin_token_ok(supplied: Optional[str]) -> bool:
    """Constant-time check of X-Admin-Token against the ADMIN_TOKEN environment variable."""
    expected = os.getenv("ADMIN_TOKEN") or ""
    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.encode(), expected.encode())


@router.delete("/cache")
async def clear_search_cache(x_admin_token: Optional[str] = Header(None)):
    """Admin endpoint to clear the search cache. Disabled unless ADMIN_TOKEN is set."""
    if not os.getenv("ADMIN_TOKEN"):
        raise HTTPException(503, "Admin endpoint disabled: ADMIN_TOKEN is not set")
    if not _admin_token_ok(x_admin_token):
        raise HTTPException(401, "Invalid or missing X-Admin-Token")
    db = require_db()
    result = await db.search_cache.delete_many({})
    return {"deleted": result.deleted_count}
