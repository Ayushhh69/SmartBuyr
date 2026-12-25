"""
/api/test: helpers for automated walks. This router is mounted only when
config.fixture_enabled() is true (APP_ENV=test, SMARTBUYR_FIXTURE_PROVIDER=1,
not on Vercel), and every route checks the flag again.
"""
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import catalog
import database
import tracker
from config import fixture_enabled
from providers import Offer, registry

router = APIRouter()


class FixtureProduct(BaseModel):
    store: str
    store_id: str
    title: str
    price: Optional[float]
    original_price: Optional[float] = None
    url: str = ""
    image_url: Optional[str] = None
    in_stock: bool = True


class FixturePrice(BaseModel):
    store: str
    store_id: str
    price: Optional[float]
    in_stock: Optional[bool] = None


class Replay(BaseModel):
    store: str
    store_id: str
    points: List[List[float]]       # [[days_ago, price], ...]


def _guard():
    if not fixture_enabled():
        raise HTTPException(404, "Not found")


@router.post("/fixture/product")
async def put_product(p: FixtureProduct):
    _guard()
    registry.fixture.put(Offer(**p.dict()))
    return {"ok": True}


@router.post("/fixture/price")
async def set_price(p: FixturePrice):
    _guard()
    registry.fixture.set_price(p.store, p.store_id, p.price, p.in_stock)
    return {"ok": True}


@router.post("/fixture/replay")
async def replay(r: Replay):
    """Record backdated prices by fetching each one through the provider interface with the clock set back."""
    _guard()
    db = database.require_db()
    now = datetime.utcnow()
    final = registry.fixture.items[(r.store, r.store_id.upper())].price
    pid = None
    for days_ago, price in sorted(r.points, key=lambda x: -x[0]):
        registry.fixture.set_price(r.store, r.store_id, price)
        offer = await registry.lookup(r.store, r.store_id, db=db)
        res = await catalog.record_offer(db, offer, source="fixture", track=True, now=now - timedelta(days=days_ago))
        pid = res["product_id"]
    registry.fixture.set_price(r.store, r.store_id, final)
    return {"product_id": pid}


@router.post("/tracker/run")
async def run_tracker():
    _guard()
    run = await tracker.run_once(database.require_db(), trigger="test", force=True)
    run.pop("_id", None)
    return run
