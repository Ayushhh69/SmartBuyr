"""
Deciding which alerts fire on a new price, and emailing their owners once.

Kinds:
  target          the price is at or below target_price
  lowest_in_days  the price is below every price recorded in the previous `days` days
  drop_percent    the price is `percent` % or more below the price when the alert was set
  any_drop        the price is below the previous recorded price
  back_in_stock   the product was out of stock and is in stock again

An alert fires once (`triggered`); its owner can re-arm it. Email goes only to
the verified address of the account that owns the alert, and each send is
claimed in the database first, so two price checks that overlap cannot both
send it.
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from bson import ObjectId

import notifier

logger = logging.getLogger(__name__)

KINDS = ("target", "lowest_in_days", "drop_percent", "any_drop", "back_in_stock")
CLAIM_SECONDS = 600           # a send claimed longer ago than this is taken to have died
MIN_EARLIER_POINTS = 2        # "lowest in N days" needs this many earlier prices in the window


def price_reaches_target(target_price, new_price) -> bool:
    """True when a target alert should fire: the new price is at or below the target."""
    try:
        return float(new_price) <= float(target_price)
    except (TypeError, ValueError):
        return False


def drop_reached(base_price, percent, new_price) -> bool:
    try:
        base, pct, new = float(base_price), float(percent), float(new_price)
    except (TypeError, ValueError):
        return False
    if base <= 0 or pct <= 0:
        return False
    return new <= base * (1 - pct / 100) + 1e-9


def lowest_in_window(earlier_prices, new_price) -> bool:
    """True when new_price is below every earlier price, given enough earlier prices to mean something."""
    try:
        new = float(new_price)
    except (TypeError, ValueError):
        return False
    earlier = [float(p) for p in earlier_prices if p is not None]
    return len(earlier) >= MIN_EARLIER_POINTS and new < min(earlier)


async def _earlier_prices(db, product_id: str, days: int, before: datetime) -> list:
    since = before - timedelta(days=days)
    cursor = db.price_history.find({"product_id": product_id, "timestamp": {"$gte": since, "$lt": before}})
    return [h.get("price") for h in await cursor.to_list(5000)]


async def should_fire(db, alert: dict, product_id: str, new_price, *, prev_price=None,
                      in_stock=None, prev_in_stock=None, at: Optional[datetime] = None) -> bool:
    kind = alert.get("kind") or "target"
    if kind == "back_in_stock":
        return prev_in_stock is False and in_stock is True
    if new_price is None:
        return False
    if kind == "target":
        return price_reaches_target(alert.get("target_price"), new_price)
    if kind == "drop_percent":
        return drop_reached(alert.get("current_price_at_creation"), alert.get("percent"), new_price)
    if kind == "any_drop":
        try:
            return prev_price is not None and float(new_price) < float(prev_price)
        except (TypeError, ValueError):
            return False
    if kind == "lowest_in_days":
        try:
            days = int(alert.get("days") or 0)
        except (TypeError, ValueError):
            return False
        if days <= 0:
            return False
        return lowest_in_window(await _earlier_prices(db, product_id, days, at or datetime.utcnow()), new_price)
    return False


async def _recipient(db, alert: dict) -> Optional[str]:
    """The verified address of the account that owns the alert, or None."""
    uid = alert.get("user_id")
    if not isinstance(uid, str) or not ObjectId.is_valid(uid):
        return None
    user = await db.users.find_one({"_id": ObjectId(uid)})
    if not user or not user.get("email_verified") or not notifier.is_valid_email(user.get("email")):
        return None
    return user["email"]


async def check_alerts(db, product_id: str, new_price, *, prev_price=None, in_stock=None,
                       prev_in_stock=None, at: Optional[datetime] = None) -> dict:
    """
    Mark the alerts this price fires and email their owners. Returns counts.
    Nothing here may raise: the caller is a search or a price check that must still succeed.

    `triggered` is set as soon as the condition holds; `notified` only after the
    mail server accepted the message. A triggered alert that could not be emailed
    is tried again on a later check, up to notifier.MAX_NOTIFY_ATTEMPTS failed sends.
    """
    out = {"triggered": 0, "emailed": 0, "failed": 0}
    try:
        configured = notifier.email_configured()
        query = {"product_id": product_id, "$or": [
            {"triggered": False},
            {"triggered": True, "notified": False,
             "notify_attempts": {"$lt": notifier.MAX_NOTIFY_ATTEMPTS},
             "notify_error": {"$nin": ["invalid address", "no verified address"]}},
        ]}
        alerts = await db.alerts.find(query).to_list(500)
    except Exception as e:
        logger.error("Alert check failed for product %s: %s", product_id, e)
        return out

    for alert in alerts:
        try:
            kind = alert.get("kind") or "target"
            fires = await should_fire(db, alert, product_id, new_price, prev_price=prev_price,
                                      in_stock=in_stock, prev_in_stock=prev_in_stock, at=at)
            if not alert.get("triggered"):
                if not fires:
                    continue
                now = datetime.utcnow()
                res = await db.alerts.update_one(
                    {"_id": alert["_id"], "triggered": {"$ne": True}},
                    {"$set": {"triggered": True, "triggered_at": now, "triggered_price": new_price,
                              "notified": False, "notify_attempts": 0}})
                if getattr(res, "modified_count", 1):
                    out["triggered"] += 1
            elif kind == "target" and not fires:
                continue        # a target alert is retried only while the price still reaches it
            price_for_mail = new_price if new_price is not None else alert.get("triggered_price")
            if not configured:
                logger.warning("Alert %s triggered for product %s at %s, but email is not configured "
                               "(set SMTP_HOST and SMTP_FROM); no email sent", alert["_id"], product_id, new_price)
                continue
            address = await _recipient(db, alert)
            if not address:
                logger.warning("Alert %s triggered but its owner has no verified address; not sent", alert["_id"])
                await db.alerts.update_one({"_id": alert["_id"]}, {"$set": {"notify_error": "no verified address"}})
                continue
            # Claim the send. Only one caller can move notify_claim from empty (or stale) to now.
            now = datetime.utcnow()
            claim = await db.alerts.update_one(
                {"_id": alert["_id"], "notified": {"$ne": True}, "$or": [
                    {"notify_claim": None}, {"notify_claim": {"$lt": now - timedelta(seconds=CLAIM_SECONDS)}}]},
                {"$set": {"notify_claim": now}})
            if getattr(claim, "modified_count", 0) != 1:
                continue        # another run is sending it, or already has
            try:
                await asyncio.to_thread(notifier.send_alert_email, {**alert, "user_email": address}, product_id, price_for_mail)
            except Exception as e:
                logger.error("Alert %s: email could not be sent (%s: %s)", alert["_id"], type(e).__name__, e)
                out["failed"] += 1
                await db.alerts.update_one(
                    {"_id": alert["_id"]},
                    {"$inc": {"notify_attempts": 1}, "$set": {"notify_error": "send failed", "notify_claim": None}})
                continue
            await db.alerts.update_one(
                {"_id": alert["_id"]},
                {"$set": {"notified": True, "notified_at": datetime.utcnow(), "notify_error": None, "notify_claim": None}})
            out["emailed"] += 1
            logger.info("Alert %s: email sent for product %s at %s", alert["_id"], product_id, new_price)
        except Exception as e:
            logger.error("Alert %s could not be processed: %s", alert.get("_id"), e)
    return out
