"""The buy-or-wait maths on known series."""
from datetime import datetime, timedelta

import guidance

NOW = datetime(2026, 6, 30, 12, 0, 0)


def series(points):
    """[(days_ago, price)] -> [(datetime, price)]"""
    return [(NOW - timedelta(days=d), p) for d, p in points]


def test_nothing_recorded():
    g = guidance.compute([], NOW)
    assert g["enough"] is False and g["reason"] == "No prices recorded yet."


def test_too_few_days_says_so_and_gives_no_numbers():
    g = guidance.compute(series([(3, 100), (2, 90), (1, 95), (0, 80)]), NOW)
    assert g["enough"] is False
    assert "Not enough history yet" in g["reason"] and "4 days" in g["reason"]
    assert "range_30" not in g and "verdict" not in g


def test_many_points_on_too_short_a_span_is_still_not_enough():
    # six days in a row: enough days, but under a week from first to last
    g = guidance.compute(series([(5, 100), (4, 99), (3, 98), (2, 97), (1, 96), (0, 95)]), NOW)
    assert g["enough"] is False and g["span_days"] == 5
    # many checks on one day count as one day
    g = guidance.compute([(NOW - timedelta(hours=h), 100 - h) for h in range(10)], NOW)
    assert g["enough"] is False and g["days_with_prices"] == 1


def test_daily_lows_take_the_lowest_of_a_day_and_skip_bad_rows():
    pts = [(NOW, 100), (NOW - timedelta(hours=2), 90), (NOW - timedelta(days=1), "110"),
           (NOW, None), (NOW, -5), ("not a date", 50)]
    assert guidance.daily_lows(pts) == [((NOW - timedelta(days=1)).date(), 110.0), (NOW.date(), 90.0)]


def test_position_in_the_30_and_90_day_ranges():
    # 90-day range 800..1200, 30-day range 900..1100, today 950
    g = guidance.compute(series([(80, 1200), (60, 800), (40, 1000), (25, 1100), (10, 900), (0, 950)]), NOW)
    assert g["enough"] is True and g["current"] == 950
    assert (g["range_30"]["low"], g["range_30"]["high"]) == (900, 1100)
    assert g["range_30"]["position"] == 0.25                       # (950-900)/(1100-900)
    assert (g["range_90"]["low"], g["range_90"]["high"]) == (800, 1200)
    assert g["range_90"]["position"] == 0.375                      # (950-800)/(1200-800)
    assert g["range_30"]["days_with_prices"] == 3 and g["range_90"]["days_with_prices"] == 6
    assert g["lowest_recorded"] == 800 and g["is_lowest_recorded"] is False
    # 900 then 950: at or below today's 950 for the last ten days; before that stretch, 800 sixty days ago
    assert g["days_at_or_below"] == 10 and g["days_since_this_low"] == 60
    assert g["verdict"]["kind"] == "mid" and g["verdict"]["heuristic"] is True and g["verdict"]["window_days"] == 90
    assert "not a prediction" in g["verdict"]["note"]


def test_lowest_recorded_price_has_no_earlier_low():
    g = guidance.compute(series([(20, 1000), (15, 1100), (10, 1050), (5, 990), (0, 900)]), NOW)
    assert g["is_lowest_recorded"] is True and g["last_this_low"] is None and g["days_since_this_low"] is None
    assert g["range_30"]["position"] == 0.0 and g["verdict"]["kind"] == "low"
    assert guidance.deal_score(g) == 100


def test_stretch_at_this_price_and_the_low_before_it():
    # 500 thirty days ago, up to 700, then down to 600 for the last three days
    g = guidance.compute(series([(30, 500), (20, 700), (10, 700), (2, 600), (1, 600), (0, 600)]), NOW)
    assert g["at_or_below_since"] == (NOW - timedelta(days=2)).date().isoformat() and g["days_at_or_below"] == 2
    assert g["days_since_this_low"] == 30
    assert g["range_30"]["position"] == 0.0                         # the 30-day window starts after the 500: 600..700, today at its low
    assert g["range_90"]["position"] == 0.5                         # (600-500)/(700-500)


def test_top_of_range_and_flat_range():
    g = guidance.compute(series([(20, 800), (15, 820), (10, 850), (5, 900), (0, 1000)]), NOW)
    assert g["verdict"]["kind"] == "high" and guidance.deal_score(g) == 0
    flat = guidance.compute(series([(20, 500), (15, 500), (10, 500), (5, 500), (0, 500)]), NOW)
    assert flat["enough"] and flat["range_30"]["position"] is None and flat["verdict"]["kind"] == "flat"
    assert guidance.deal_score(flat) is None
    assert guidance.deal_score({"enough": False}) is None and guidance.deal_score(None) is None


def test_stale_record_is_reported():
    g = guidance.compute(series([(40, 800), (35, 820), (30, 850), (25, 900), (12, 1000)]), NOW)
    assert g["stale_days"] == 12 and g["current_day"] == (NOW - timedelta(days=12)).date().isoformat()
    assert g["range_30"]["days_with_prices"] == 2 and g["range_30"]["covers_full_window"] is True
    fresh = guidance.compute(series([(8, 800), (6, 820), (4, 850), (2, 900), (0, 1000)]), NOW)
    assert fresh["range_30"]["covers_full_window"] is False and fresh["range_90"]["covers_full_window"] is False
