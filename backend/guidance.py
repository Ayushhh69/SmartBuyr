"""
Buy-or-wait guidance, computed only from prices SmartBuyr has recorded.

Everything here is arithmetic on past points. Nothing predicts a future price;
the one judgement (the "verdict") is a rule of thumb and is labelled as one.
"""
from datetime import datetime, timedelta
from typing import Optional

MIN_DAYS_WITH_PRICES = 5     # distinct days that have at least one recorded price
MIN_SPAN_DAYS = 7            # first to last recorded day
LOW_BAND = 0.15              # bottom 15% of the range counts as "near the low"
HIGH_BAND = 0.70             # top 30% of the range counts as "near the high"
HEURISTIC_NOTE = ("A rule of thumb from the prices SmartBuyr has recorded, not a prediction. "
                  "A price can still fall or rise tomorrow.")


def daily_lows(points) -> list:
    """[(date, lowest price that day)] in date order, from [(datetime, price)]."""
    days = {}
    for ts, price in points:
        try:
            price = float(price)
        except (TypeError, ValueError):
            continue
        if price <= 0 or not isinstance(ts, datetime):
            continue
        d = ts.date()
        if d not in days or price < days[d]:
            days[d] = price
    return sorted(days.items())


def _window(series, today, days: int, first_day) -> Optional[dict]:
    start = today - timedelta(days=days)
    inside = [(d, p) for d, p in series if d > start]
    if not inside:
        return None
    prices = [p for _, p in inside]
    low, high, current = min(prices), max(prices), inside[-1][1]
    position = None if high == low else round((current - low) / (high - low), 3)
    return {
        "days": days, "low": low, "high": high, "days_with_prices": len(inside),
        "position": position,                      # 0 = at the low, 1 = at the high, None = the price never moved
        "covers_full_window": first_day <= start + timedelta(days=1),
        "first_day": inside[0][0].isoformat(),
    }


def compute(points, now: Optional[datetime] = None) -> dict:
    """
    points: [(datetime, price)] for one product (any order, several per day allowed).
    Returns {"enough": False, "reason": ...} when the record is too thin to say anything.
    """
    now = now or datetime.utcnow()
    series = daily_lows(points)
    if not series:
        return {"enough": False, "reason": "No prices recorded yet.", "days_with_prices": 0, "span_days": 0}
    first_day, last_day = series[0][0], series[-1][0]
    span = (last_day - first_day).days
    if len(series) < MIN_DAYS_WITH_PRICES or span < MIN_SPAN_DAYS:
        return {
            "enough": False, "days_with_prices": len(series), "span_days": span,
            "reason": (f"Not enough history yet: prices on {len(series)} day{'s' if len(series) != 1 else ''} "
                       f"over {span} day{'s' if span != 1 else ''}. Guidance needs prices on at least "
                       f"{MIN_DAYS_WITH_PRICES} days across at least {MIN_SPAN_DAYS} days."),
        }

    today = now.date()
    current = series[-1][1]
    w30 = _window(series, today, 30, first_day)
    w90 = _window(series, today, 90, first_day)

    # How long the price has been at or below today's, and when it was last this low before that.
    i = len(series) - 1
    while i > 0 and series[i - 1][1] <= current:
        i -= 1
    stretch_start = series[i][0]
    earlier = [d for d, p in series[:i] if p <= current]
    last_this_low = earlier[-1] if earlier else None
    lowest_recorded = min(p for _, p in series)

    basis = w90 if (w90 and w90["days_with_prices"] > (w30["days_with_prices"] if w30 else 0)) else (w30 or w90)
    verdict = None
    if basis:
        pos = basis["position"]
        if pos is None:
            verdict = {"kind": "flat", "text": f"The recorded price has not moved in the last {basis['days']} days."}
        elif pos <= LOW_BAND:
            verdict = {"kind": "low", "text": f"Near the bottom of its recorded range for the last {basis['days']} days."}
        elif pos >= HIGH_BAND:
            verdict = {"kind": "high", "text": f"Near the top of its recorded range for the last {basis['days']} days. It has been lower."}
        else:
            verdict = {"kind": "mid", "text": f"In the middle of its recorded range for the last {basis['days']} days."}
        verdict.update(heuristic=True, note=HEURISTIC_NOTE, window_days=basis["days"])

    return {
        "enough": True,
        "current": current,
        "current_day": last_day.isoformat(),
        "stale_days": (today - last_day).days,          # how old the newest recorded price is
        "days_with_prices": len(series), "span_days": span,
        "first_day": first_day.isoformat(),
        "range_30": w30, "range_90": w90,
        "lowest_recorded": lowest_recorded,
        "is_lowest_recorded": current <= lowest_recorded,
        "at_or_below_since": stretch_start.isoformat(),
        "days_at_or_below": (today - stretch_start).days,
        "last_this_low": last_this_low.isoformat() if last_this_low else None,
        "days_since_this_low": (today - last_this_low).days if last_this_low else None,
        "verdict": verdict,
        "basis": "recorded prices only",
    }


def deal_score(g: dict) -> Optional[int]:
    """
    0-100, higher = lower in its own recorded range (not against the list price).
    A heuristic; None when there is not enough history or the price never moved.
    """
    if not g or not g.get("enough"):
        return None
    w = g.get("range_90") or g.get("range_30")
    if not w or w.get("position") is None:
        return None
    return int(round((1 - w["position"]) * 100))
