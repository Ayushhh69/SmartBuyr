import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from config import DEFAULT_ORIGINS, _origins, allowed_origins, fixture_enabled  # noqa: F401  (re-exported)
from database import connect_db, close_db
from logging_setup import setup_logging
from routers import (account, admin, alerts, auth as auth_router, price_history, products, reviews,
                     search, sellers, site, track)

setup_logging()
access_log = logging.getLogger("smartbuyr.access")

app = FastAPI(
    title="SmartBuyr API",
    description="E-Commerce Price Analysis & Review Platform",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_log(request: Request, call_next):
    """One structured line per request: method, path, status, time taken, request id. No query string, no body."""
    rid = request.headers.get("x-request-id", "")[:64] or uuid.uuid4().hex[:16]
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        access_log.exception("request failed", extra={"request_id": rid, "method": request.method, "path": request.url.path})
        raise
    response.headers["X-Request-ID"] = rid
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    access_log.info("request", extra={
        "request_id": rid, "method": request.method, "path": request.url.path,
        "status": response.status_code, "ms": round((time.perf_counter() - started) * 1000, 1)})
    return response


@app.on_event("startup")
async def startup():
    await connect_db()

@app.on_event("shutdown")
async def shutdown():
    await close_db()

app.include_router(products.router,      prefix="/api/products",      tags=["Products"])
app.include_router(reviews.router,       prefix="/api/reviews",        tags=["Reviews"])
app.include_router(price_history.router, prefix="/api/price-history",  tags=["Price History"])
app.include_router(alerts.router,        prefix="/api/alerts",         tags=["Alerts"])
app.include_router(sellers.router,       prefix="/api/sellers",        tags=["Sellers"])
app.include_router(search.router,        prefix="/api/search",         tags=["Live Search"])
app.include_router(auth_router.router,   prefix="/api/auth",           tags=["Accounts"])
app.include_router(account.router,       prefix="/api/me",             tags=["Accounts"])
app.include_router(track.router,         prefix="/api",                tags=["Tracking"])
app.include_router(site.router,          prefix="/api",                tags=["Site"])
app.include_router(admin.router,         prefix="/api",                tags=["Admin"])

if fixture_enabled():
    # Test helpers. fixture_enabled() is false on Vercel and whenever APP_ENV is not "test".
    from routers import testing
    app.include_router(testing.router, prefix="/api/test", tags=["Test only"])
    logging.getLogger(__name__).warning("FIXTURE PRICE SOURCE IS ON: prices are test data, no store is contacted")

@app.get("/")
async def root():
    return {"message": "SmartBuyr API is running", "version": "1.0.0"}
