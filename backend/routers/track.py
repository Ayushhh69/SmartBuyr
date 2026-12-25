"""
"Paste a link", the outbound store redirect, and the lookups the browser
extension uses.
"""
import logging
from datetime import datetime
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

import auth
import catalog
import links
from config import env
from database import require_db
from providers import STORE_NAMES, ProviderError, ProviderNotConfigured, RateLimited, registry
from ratelimit import limit

router = APIRouter()
logger = logging.getLogger(__name__)


class TrackIn(BaseModel):
    url: str


def affiliate_tag(store: str) -> str:
    return env({"amazon": "AFFILIATE_AMAZON_TAG", "flipkart": "AFFILIATE_FLIPKART_ID"}.get(store, ""))


def _parse(url: str) -> dict:
    try:
        return links.parse_product_url(url)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/track", dependencies=[Depends(limit("track", 20, 300))])
async def track_link(data: TrackIn, request: Request):
    """
    Resolve an Amazon.in or Flipkart product link through the price source for
    that store, record the product and start tracking it. When the caller is
    signed in it also goes on their watchlist.
    """
    db = require_db()
    ref = _parse(data.url)
    store, store_id = ref["store"], ref["store_id"]
    existing = await catalog.find_by_store_id(db, store, store_id)
    created = False
    if existing and existing.get("current_price") is not None:
        pid = str(existing["_id"])
        if not existing.get("tracked"):
            await db.products.update_one({"_id": existing["_id"]}, {"$set": {"tracked": True}})
    else:
        try:
            offer = await registry.lookup(store, store_id, db=db)
        except ProviderNotConfigured as e:
            raise HTTPException(503, f"{e}. The link was read, but there is no way to fetch its price yet.")
        except RateLimited:
            raise HTTPException(503, f"{STORE_NAMES[store]} asked SmartBuyr to slow down. Try again in a few minutes.")
        except ProviderError as e:
            logger.warning("track: %s lookup failed: %s", store, e)
            raise HTTPException(502, f"{STORE_NAMES[store]} could not be read just now, so this product is not tracked yet. Try again later.")
        if offer is None:
            raise HTTPException(404, f"{STORE_NAMES[store]} did not return a product for that link.")
        offer.store_id = offer.store_id or store_id
        if not offer.url:
            offer.url = ref["url"]
        try:
            res = await catalog.record_offer(db, offer, source=registry.for_store(store)[0].kind, track=True, existing=existing)
        except ValueError as e:
            raise HTTPException(409, str(e))
        pid, created = res["product_id"], res["created"]
    product = catalog.public_product(await db.products.find_one({"_id": ObjectId(pid)}))
    user = await auth.optional_user(request)
    on_watchlist = False
    if user:
        uid = auth.user_id_of(user)
        await db.user_items.update_one(
            {"user_id": uid, "kind": "saved", "key": f"pid:{pid}"},
            {"$setOnInsert": {"user_id": uid, "kind": "saved", "key": f"pid:{pid}", "product_id": pid,
                              "item": {"_id": pid, "name": product["name"], "image_url": product.get("image_url"),
                                       "source": store},
                              "price": product.get("current_price"), "at": datetime.utcnow(), "note": None}},
            upsert=True)
        on_watchlist = True
    return {"product": product, "created": created, "on_watchlist": on_watchlist}


@router.get("/track/lookup", dependencies=[Depends(limit("lookup", 120, 60))])
async def lookup_link(url: str = Query(..., min_length=8, max_length=2000)):
    """Is this product page already tracked? Reads only SmartBuyr's own record; no store is contacted."""
    db = require_db()
    ref = _parse(url)
    product = await catalog.find_by_store_id(db, ref["store"], ref["store_id"])
    if not product:
        return {"tracked": False, "store": ref["store"], "store_id": ref["store_id"]}
    return {"tracked": True, "store": ref["store"], "store_id": ref["store_id"], "product": catalog.public_product(product)}


@router.get("/go", dependencies=[Depends(limit("go", 60, 60))])
async def go(request: Request, pid: Optional[str] = None, store: Optional[str] = None, u: Optional[str] = None):
    """
    Send the visitor to the store. The destination is either a link SmartBuyr
    recorded for the product (pid + store), or `u`, and in both cases it must
    be an https address on an allowed store domain or the redirect is refused.
    The store's affiliate tag is added when one is configured, and the click is
    counted (product, store, time, and the account id when signed in).
    """
    db = require_db()
    target, product_id = None, None
    if pid:
        if not ObjectId.is_valid(pid):
            raise HTTPException(400, "Invalid product ID")
        product = await db.products.find_one({"_id": ObjectId(pid)})
        if not product:
            raise HTTPException(404, "Product not found")
        product_id = pid
        want = (store or "").lower()
        candidates = [s.get("url") for s in product.get("seller_prices") or []
                      if not want or (s.get("seller_name") or "").lower() == STORE_NAMES.get(want, want).lower()]
        if not want or product.get("store") == want:
            candidates.append(product.get("url"))
        target = next((c for c in candidates if c and links.store_of_url(c) and (not want or links.store_of_url(c) == want)), None)
        if not target:
            raise HTTPException(404, "No store link is recorded for this product")
    elif u:
        target = u.strip()
    else:
        raise HTTPException(400, "Nothing to open")
    dest_store = links.store_of_url(target)
    if not dest_store:
        raise HTTPException(400, "That address is not an Amazon.in or Flipkart link, so SmartBuyr will not redirect to it")
    target = links.with_affiliate_tag(target, dest_store, affiliate_tag(dest_store))
    user = await auth.optional_user(request)
    try:
        await db.clicks.insert_one({"product_id": product_id, "store": dest_store, "at": datetime.utcnow(),
                                    "user_id": auth.user_id_of(user) if user else None,
                                    "affiliate": bool(affiliate_tag(dest_store))})
    except Exception as e:
        logger.error("click not recorded: %s", e)
    return RedirectResponse(target, status_code=302, headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
