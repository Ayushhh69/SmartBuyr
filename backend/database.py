import logging
import os

from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ASCENDING, DESCENDING

logger = logging.getLogger(__name__)

MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
DB_NAME   = os.getenv("DB_NAME", "smartbuyr")

client: AsyncIOMotorClient = None
db = None


async def ensure_indexes(database):
    """Create every index the app relies on. Each one is attempted on its own so one failure cannot hide the rest."""
    specs = [
        ("products", [("name", "text"), ("description", "text")], {}),
        ("products", [("category", ASCENDING)], {}),
        ("products", [("current_price", ASCENDING)], {}),
        ("products", [("store", ASCENDING), ("store_id", ASCENDING)], {}),
        ("products", [("tracked", ASCENDING), ("next_check_at", ASCENDING)], {}),
        ("price_history", [("product_id", ASCENDING), ("timestamp", DESCENDING)], {}),
        ("price_history", [("seller_id", ASCENDING)], {}),
        ("price_history", [("timestamp", DESCENDING)], {}),
        ("reviews", [("product_id", ASCENDING)], {}),
        ("reviews", [("user_id", ASCENDING)], {}),
        ("reviews", [("rating", ASCENDING)], {}),
        ("alerts", [("user_id", ASCENDING)], {}),
        ("alerts", [("product_id", ASCENDING)], {}),
        ("users", [("email", ASCENDING)], {"unique": True}),
        ("users", [("google_sub", ASCENDING)], {"unique": True, "sparse": True}),
        ("sessions", [("expires_at", ASCENDING)], {"expireAfterSeconds": 0}),
        ("sessions", [("user_id", ASCENDING)], {}),
        ("login_codes", [("expires_at", ASCENDING)], {"expireAfterSeconds": 0}),
        ("login_codes", [("token_hash", ASCENDING)], {}),
        ("user_items", [("user_id", ASCENDING), ("kind", ASCENDING), ("key", ASCENDING)], {"unique": True}),
        ("user_items", [("kind", ASCENDING), ("product_id", ASCENDING)], {}),
        ("clicks", [("at", DESCENDING)], {}),
        ("clicks", [("user_id", ASCENDING)], {}),
        ("rate_limits", [("expires_at", ASCENDING)], {"expireAfterSeconds": 0}),
        ("tracker_runs", [("started_at", DESCENDING)], {}),
    ]
    for collection, keys, options in specs:
        try:
            await database[collection].create_index(keys, **options)
        except Exception as e:
            logger.error("index on %s %s not created: %s", collection, keys, e)


async def connect_db():
    global client, db
    try:
        client = AsyncIOMotorClient(MONGO_URL, serverSelectionTimeoutMS=2000)
        candidate = client[DB_NAME]
        # Ping the server to verify connection
        await client.admin.command('ping')
    except Exception as e:
        logger.warning("Could not connect to MongoDB: %s", e)
        db = None
        return
    await ensure_indexes(candidate)
    db = candidate
    logger.info("Connected to MongoDB: %s", DB_NAME)


async def close_db():
    global client
    if client:
        client.close()

def get_db():
    return db


def require_db():
    """The database, or a clean 503 when it is not connected (instead of a 500)."""
    if db is None:
        raise HTTPException(503, "Database unavailable")
    return db
