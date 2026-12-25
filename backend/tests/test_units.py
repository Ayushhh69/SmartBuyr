import pytest

from routers.price_history import price_reaches_target
from routers.search import _admin_token_ok, _merge_results
from scrapers import amazon, flipkart


@pytest.mark.parametrize("target,new,expected", [
    (100, 99.99, True),
    (100, 100, True),       # at the target counts
    (100, 100.01, False),
    ("100", 90, True),      # tolerant of numbers stored as text
    (None, 90, False),
    (100, None, False),
    ("abc", 90, False),
])
def test_price_reaches_target(target, new, expected):
    assert price_reaches_target(target, new) is expected


def test_admin_token_ok(monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    assert not _admin_token_ok("x") and not _admin_token_ok(None)
    monkeypatch.setenv("ADMIN_TOKEN", "tok")
    assert _admin_token_ok("tok")
    assert not _admin_token_ok("tok ") and not _admin_token_ok("") and not _admin_token_ok(None)


def test_merge_results_interleaves():
    assert _merge_results([1, 3, 5], [2]) == [1, 2, 3, 5]


@pytest.mark.parametrize("mod", [amazon, flipkart])
@pytest.mark.parametrize("raw,expected", [
    ("₹24,999", 24999.0), ("24999.00", 24999.0), (" ₹ 1,29,900 ", 129900.0),
    ("", None), (None, None), ("Currently unavailable", None),
])
def test_clean_price(mod, raw, expected):
    assert mod._clean_price(raw) == expected


@pytest.mark.parametrize("mod", [amazon, flipkart])
@pytest.mark.parametrize("raw,expected", [
    ("(1,234)", 1234), ("1,234 ratings", 1234), ("1.2K ratings", 1200), ("12K Ratings", 12000),
    ("567", 567), ("", None), (None, None), ("no reviews", None),
])
def test_clean_reviews(mod, raw, expected):
    assert mod._clean_reviews(raw) == expected


def test_clean_rating():
    assert amazon._clean_rating("4.5 out of 5 stars") == 4.5
    assert amazon._clean_rating("") is None and amazon._clean_rating("no rating") is None
    assert flipkart._clean_rating(" 4.3 ") == 4.3
    assert flipkart._clean_rating("") is None and flipkart._clean_rating(None) is None


def test_amazon_extract_asin():
    assert amazon._extract_asin("https://www.amazon.in/Some-Thing/dp/B0ABCDE123/ref=sr_1_1") == "B0ABCDE123"
    assert amazon._extract_asin("https://www.amazon.in/s?k=phone") is None


def test_flipkart_clean_discount():
    assert flipkart._clean_discount("25% off") == 25
    assert flipkart._clean_discount("") is None and flipkart._clean_discount(None) is None
