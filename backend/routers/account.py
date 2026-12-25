"""
/api/me: what belongs to the signed-in account. The watchlist (saved products)
and recently viewed follow the account across devices; what an anonymous
browser collected is merged in on first sign-in; export and deletion.
"""
import json
from datetime import datetime
from typing import List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

import auth
from database import require_db

router = APIRouter()

KINDS = ("saved", "recent")
CAPS = {"saved": 200, "recent": 20}
ITEM_KEYS = ("_id", "name", "title", "price", "current_price", "image_url", "product_url", "source",
             "brand", "category", "store", "store_id")


class Item(BaseModel):
    key: str
    item: dict = {}
    price: Optional[float] = None
    at: Optional[str] = None
    note: Optional[str] = None


class Merge(BaseModel):
    device_id: Optional[str] = None
    saved: List[Item] = []
    recent: List[Item] = []


class DeleteAccount(BaseModel):
    confirm: str


def clean_item(item: dict) -> dict:
    """Keep only the display fields of a product snapshot, at a bounded size."""
    out = {}
    for k in ITEM_KEYS:
        v = (item or {}).get(k)
        if isinstance(v, str):
            out[k] = v[:500]
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = v
    return out


def _when(text: Optional[str]) -> datetime:
    try:
        return datetime.fromisoformat((text or "").replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return datetime.utcnow()


def _doc(uid: str, kind: str, entry: Item) -> Optional[dict]:
    key = (entry.key or "").strip()[:600]
    if not key:
        return None
    pid = key[4:] if key.startswith("pid:") and ObjectId.is_valid(key[4:]) else None
    return {"user_id": uid, "kind": kind, "key": key, "product_id": pid, "item": clean_item(entry.item),
            "price": entry.price, "at": _when(entry.at), "note": (entry.note or "")[:280] or None}


def _public(doc: dict) -> dict:
    return {"key": doc["key"], "item": doc.get("item") or {}, "price": doc.get("price"),
            "at": doc.get("at"), "product_id": doc.get("product_id"), "note": doc.get("note")}


async def _mark_tracked(db, pid: Optional[str]):
    if pid:
        await db.products.update_one({"_id": ObjectId(pid)}, {"$set": {"tracked": True}})


async def _trim(db, uid: str, kind: str):
    extra = await db.user_items.find({"user_id": uid, "kind": kind}).sort("at", -1).skip(CAPS[kind]).to_list(1000)
    if extra:
        await db.user_items.delete_many({"_id": {"$in": [d["_id"] for d in extra]}})


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise HTTPException(404, "Unknown list")
    return kind


@router.get("/items/{kind}")
async def list_items(kind: str, user: dict = Depends(auth.require_user)):
    """The account's saved products (the watchlist) or recently viewed, newest first, with today's recorded price."""
    db = require_db()
    docs = await db.user_items.find({"user_id": auth.user_id_of(user), "kind": _kind(kind)}).sort("at", -1).to_list(500)
    pids = [ObjectId(d["product_id"]) for d in docs if d.get("product_id")]
    live = {}
    if pids:
        async for p in db.products.find({"_id": {"$in": pids}},
                                        {"current_price": 1, "lowest_price": 1, "in_stock": 1, "last_checked_at": 1, "name": 1}):
            live[str(p["_id"])] = p
    out = []
    for d in docs:
        row = _public(d)
        p = live.get(d.get("product_id"))
        if p:
            row.update(current_price=p.get("current_price"), lowest_price=p.get("lowest_price"),
                       in_stock=p.get("in_stock"), checked_at=p.get("last_checked_at"))
        out.append(row)
    return {"items": out}


@router.put("/items/{kind}")
async def put_item(kind: str, entry: Item, user: dict = Depends(auth.require_user)):
    db = require_db()
    uid = auth.user_id_of(user)
    doc = _doc(uid, _kind(kind), entry)
    if not doc:
        raise HTTPException(422, "The item has no key")
    if not entry.at:
        doc["at"] = datetime.utcnow()
    await db.user_items.update_one({"user_id": uid, "kind": kind, "key": doc["key"]}, {"$set": doc}, upsert=True)
    if kind == "saved":
        await _mark_tracked(db, doc["product_id"])
    await _trim(db, uid, kind)
    return {"saved": True}


@router.delete("/items/{kind}")
async def delete_item(kind: str, key: str = Query(..., min_length=1), user: dict = Depends(auth.require_user)):
    db = require_db()
    res = await db.user_items.delete_one({"user_id": auth.user_id_of(user), "kind": _kind(kind), "key": key})
    if res.deleted_count == 0:
        raise HTTPException(404, "Not in your list")
    return {"removed": True}


@router.post("/merge")
async def merge(data: Merge, user: dict = Depends(auth.require_user)):
    """
    Bring what this browser collected before sign-in into the account. Existing
    account entries win; nothing the browser had is dropped unless the list is full.
    """
    db = require_db()
    uid = auth.user_id_of(user)
    added = {"saved": 0, "recent": 0, "alerts": 0}
    for kind, entries in (("saved", data.saved[:CAPS["saved"]]), ("recent", data.recent[:CAPS["recent"]])):
        for entry in entries:
            doc = _doc(uid, kind, entry)
            if not doc:
                continue
            res = await db.user_items.update_one({"user_id": uid, "kind": kind, "key": doc["key"]},
                                                 {"$setOnInsert": doc}, upsert=True)
            if res.upserted_id is not None:
                added[kind] += 1
                if kind == "saved":
                    await _mark_tracked(db, doc["product_id"])
        await _trim(db, uid, kind)
    # Alerts made before accounts existed carry this browser's random id as their owner.
    # An account id is never accepted here, so this cannot be used to take another account's alerts.
    device = (data.device_id or "").strip()
    if device and 8 <= len(device) <= 80 and not ObjectId.is_valid(device):
        res = await db.alerts.update_many({"user_id": device}, {"$set": {"user_id": uid, "user_email": user["email"]}})
        added["alerts"] = res.modified_count
    return {"merged": added}


async def _export(db, user: dict) -> dict:
    uid = auth.user_id_of(user)
    items = await db.user_items.find({"user_id": uid}).sort("at", -1).to_list(2000)
    alerts = await db.alerts.find({"user_id": uid}).sort("created_at", -1).to_list(2000)
    clicks = await db.clicks.find({"user_id": uid}).sort("at", -1).to_list(5000)
    for group in (alerts, clicks):
        for d in group:
            d["_id"] = str(d["_id"])
            d.pop("notify_claim", None)
    return {
        "exported_at": datetime.utcnow(),
        "account": auth.public_user(user),
        "watchlist": [_public(d) for d in items if d["kind"] == "saved"],
        "recently_viewed": [_public(d) for d in items if d["kind"] == "recent"],
        "alerts": alerts,
        "store_link_clicks": [{"product_id": c.get("product_id"), "store": c.get("store"), "at": c.get("at")} for c in clicks],
    }


@router.get("/export")
async def export(user: dict = Depends(auth.require_user)):
    """Everything SmartBuyr holds about the account, as a JSON download."""
    db = require_db()
    body = json.dumps(await _export(db, user), default=str, indent=2, ensure_ascii=False)
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="smartbuyr-export.json"'})


@router.delete("")
@router.delete("/", include_in_schema=False)
async def delete_account(data: DeleteAccount, response: Response, user: dict = Depends(auth.require_user)):
    """Delete the account and what belongs to it. Click records are kept without the account id."""
    db = require_db()
    if auth.normalise_email(data.confirm) != user["email"]:
        raise HTTPException(422, "Type your account's email address to confirm")
    uid = auth.user_id_of(user)
    await db.user_items.delete_many({"user_id": uid})
    await db.alerts.delete_many({"user_id": uid})
    await db.clicks.update_many({"user_id": uid}, {"$set": {"user_id": None}})
    await db.login_codes.delete_many({"_id": user["email"]})
    await db.sessions.delete_many({"user_id": user["_id"]})
    await db.users.delete_one({"_id": user["_id"]})
    auth.clear_cookie(response)
    return {"deleted": True}
