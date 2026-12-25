from datetime import datetime
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import auth
from alerts_engine import KINDS
from database import require_db
from notifier import email_configured

router = APIRouter()

MAX_ALERTS_PER_ACCOUNT = 100


class AlertIn(BaseModel):
    product_id: str
    kind: str = "target"
    target_price: Optional[float] = None
    days: Optional[int] = None
    percent: Optional[float] = None
    # Sent by older clients. Ignored: the owner is the signed-in account and the
    # address is the account's verified one.
    user_id: Optional[str] = None
    user_email: Optional[str] = None


def fix_id(doc):
    if doc and "_id" in doc:
        doc["_id"] = str(doc["_id"])
        doc.pop("notify_claim", None)
    return doc


async def _mine(db, uid: str) -> list:
    alerts = [fix_id(a) async for a in db.alerts.find({"user_id": uid}).sort("created_at", -1)]
    pids = list({ObjectId(a["product_id"]) for a in alerts if ObjectId.is_valid(str(a.get("product_id")))})
    prices = {}
    if pids:
        async for p in db.products.find({"_id": {"$in": pids}}, {"current_price": 1, "in_stock": 1}):
            prices[str(p["_id"])] = p
    for a in alerts:
        p = prices.get(a.get("product_id"))
        a["current_price"] = p.get("current_price") if p else None
        a["in_stock"] = p.get("in_stock") if p else None
        a["kind"] = a.get("kind") or "target"
    return alerts


@router.get("/config")
async def get_alert_config():
    """Tells the UI whether a triggered alert will really be emailed."""
    return {"email_configured": email_configured()}


@router.get("/user/{user_id}")
async def get_user_alerts(user_id: str, user: dict = Depends(auth.require_user)):
    """Kept for older clients. Only the account's own id is answered."""
    db = require_db()
    if user_id != auth.user_id_of(user):
        raise HTTPException(403, "These alerts belong to another account")
    return await _mine(db, user_id)


@router.get("/")
async def my_alerts(user: dict = Depends(auth.require_user)):
    return await _mine(require_db(), auth.user_id_of(user))


@router.post("/", status_code=201)
async def create_alert(data: AlertIn, user: dict = Depends(auth.require_user)):
    db = require_db()
    uid = auth.user_id_of(user)
    if data.kind not in KINDS:
        raise HTTPException(422, "Unknown alert type")
    product = await db.products.find_one({"_id": ObjectId(data.product_id)}) if ObjectId.is_valid(data.product_id) else None
    if not product:
        raise HTTPException(404, "Product not found")
    params = {"target_price": None, "days": None, "percent": None}
    if data.kind == "target":
        if not data.target_price or data.target_price <= 0:
            raise HTTPException(422, "Enter the price you are waiting for, in rupees")
        params["target_price"] = float(data.target_price)
    elif data.kind == "lowest_in_days":
        if not data.days or not 7 <= data.days <= 365:
            raise HTTPException(422, "Choose a number of days between 7 and 365")
        params["days"] = int(data.days)
    elif data.kind == "drop_percent":
        if not data.percent or not 1 <= data.percent <= 90:
            raise HTTPException(422, "Choose a drop between 1 and 90 percent")
        params["percent"] = float(data.percent)
    if await db.alerts.count_documents({"user_id": uid}) >= MAX_ALERTS_PER_ACCOUNT:
        raise HTTPException(409, f"An account can hold {MAX_ALERTS_PER_ACCOUNT} alerts. Delete one first.")
    if await db.alerts.find_one({"user_id": uid, "product_id": data.product_id, "kind": data.kind,
                                 "triggered": False, **params}):
        raise HTTPException(409, "You already have this alert")

    doc = {
        "user_id": uid, "user_email": user["email"], "product_id": data.product_id,
        "product_name": product["name"], "kind": data.kind, **params,
        "current_price_at_creation": product.get("current_price"),
        "triggered": False, "triggered_at": None, "notified": False, "notified_at": None,
        "notify_attempts": 0, "notify_claim": None, "created_at": datetime.utcnow(),
    }
    result = await db.alerts.insert_one(doc)
    await db.products.update_one({"_id": product["_id"]}, {"$set": {"tracked": True}})
    return {"id": str(result.inserted_id), "message": "Alert created"}


async def _own(db, alert_id: str, user: dict) -> dict:
    if not ObjectId.is_valid(alert_id):
        raise HTTPException(400, "Invalid alert ID")
    # Another account's alert is reported exactly like one that does not exist.
    alert = await db.alerts.find_one({"_id": ObjectId(alert_id), "user_id": auth.user_id_of(user)})
    if not alert:
        raise HTTPException(404, "Alert not found")
    return alert


@router.delete("/{alert_id}")
async def delete_alert(alert_id: str, user: dict = Depends(auth.require_user)):
    db = require_db()
    alert = await _own(db, alert_id, user)
    await db.alerts.delete_one({"_id": alert["_id"], "user_id": auth.user_id_of(user)})
    return {"message": "Alert deleted"}


@router.post("/{alert_id}/rearm")
async def rearm_alert(alert_id: str, user: dict = Depends(auth.require_user)):
    """Watch again after an alert has fired. The comparison price becomes today's recorded price."""
    db = require_db()
    alert = await _own(db, alert_id, user)
    product = await db.products.find_one({"_id": ObjectId(alert["product_id"])}) if ObjectId.is_valid(alert["product_id"]) else None
    update = {"triggered": False, "triggered_at": None, "triggered_price": None, "notified": False,
              "notified_at": None, "notify_attempts": 0, "notify_error": None, "notify_claim": None,
              "rearmed_at": datetime.utcnow()}
    if product and product.get("current_price") is not None:
        update["current_price_at_creation"] = product["current_price"]
    await db.alerts.update_one({"_id": alert["_id"]}, {"$set": update})
    return {"message": "Alert re-armed"}
