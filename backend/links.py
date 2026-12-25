"""
Store links: reading a pasted product URL, and the allow-list every outbound
redirect is checked against. Pure functions, no network.
"""
import re
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Registered store domains. A host matches when it IS one of these or ends with ".<domain>".
STORE_DOMAINS = {"amazon": ("amazon.in",), "flipkart": ("flipkart.com",)}
SHORT_LINK_HOSTS = ("amzn.in", "amzn.to", "fkrt.it", "fkrt.cc")

_ASIN_PATH = re.compile(r"/(?:dp|gp/product|gp/aw/d|product)/([A-Z0-9]{10})(?:[/?]|$)", re.I)
_FK_PID = re.compile(r"^[A-Z0-9]{16}$")
_FK_PATH = re.compile(r"/p/(itm[a-z0-9]+)", re.I)


def _split(url: str):
    if not isinstance(url, str):
        return None
    url = url.strip()
    if len(url) > 2000 or any(c in url for c in "\r\n\t\\ "):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None or port not in (None, 443):
        return None
    return parts


def store_of_host(host: str) -> Optional[str]:
    host = (host or "").lower().rstrip(".")
    for store, domains in STORE_DOMAINS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return store
    return None


def store_of_url(url: str) -> Optional[str]:
    """Which allowed store an https URL points at, or None. This is the redirect allow-list."""
    parts = _split(url)
    return store_of_host(parts.hostname) if parts else None


def flipkart_pid(url: str) -> Optional[str]:
    try:
        q = dict(parse_qsl(urlsplit(url).query))
    except ValueError:
        return None
    pid = (q.get("pid") or "").upper()
    return pid if _FK_PID.match(pid) else None


def parse_product_url(url: str) -> dict:
    """
    {"store", "store_id", "url"} for an Amazon.in or Flipkart product link.
    Raises ValueError with a sentence fit to show the user.
    """
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Paste a product link from Amazon.in or Flipkart.")
    text = url.strip()
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I):
        text = "https://" + text
    if text.lower().startswith("http://"):
        text = "https://" + text[7:]
    parts = _split(text)
    if not parts:
        raise ValueError("That does not look like a web link. Paste the product page's address.")
    host = parts.hostname.lower()
    if host in SHORT_LINK_HOSTS:
        raise ValueError("Short links cannot be read. Open the link, then paste the full product page address.")
    store = store_of_host(host)
    if store == "amazon":
        m = _ASIN_PATH.search(parts.path)
        if not m:
            raise ValueError("That Amazon link is not a product page. A product address contains /dp/ and a 10-character code.")
        asin = m.group(1).upper()
        return {"store": "amazon", "store_id": asin, "url": f"https://www.amazon.in/dp/{asin}"}
    if store == "flipkart":
        pid = flipkart_pid(text)
        if not pid or not _FK_PATH.search(parts.path):
            raise ValueError("That Flipkart link is not a product page. A product address contains /p/ and a pid.")
        clean = urlunsplit(("https", "www.flipkart.com", parts.path, urlencode({"pid": pid}), ""))
        return {"store": "flipkart", "store_id": pid, "url": clean}
    raise ValueError("Only Amazon.in and Flipkart product links can be tracked.")


def with_affiliate_tag(url: str, store: str, tag: str) -> str:
    """The URL with the store's affiliate parameter set (replacing any tag already there)."""
    if not tag:
        return url
    param = {"amazon": "tag", "flipkart": "affid"}.get(store)
    if not param:
        return url
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() != param]
    query.append((param, tag))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
