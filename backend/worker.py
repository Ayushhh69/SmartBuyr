"""
Long-running price tracker for a server:  python worker.py

Wakes every TRACKER_TICK_SECONDS (default 60), runs one tracker pass over the
products that are due, and sleeps. Safe to run next to the web app and next to
a second worker: the database lock lets only one pass run at a time.
"""
import asyncio
import logging
import signal

import database
import tracker
from config import env_int
from logging_setup import setup_logging

logger = logging.getLogger("worker")


async def main():
    setup_logging()
    stop = asyncio.Event()
    for sig in (getattr(signal, "SIGINT", None), getattr(signal, "SIGTERM", None)):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        except (NotImplementedError, TypeError, ValueError):
            pass    # Windows: Ctrl+C raises KeyboardInterrupt instead
    tick = max(5, env_int("TRACKER_TICK_SECONDS", 60))
    logger.info("worker started; tick every %ss", tick)
    while not stop.is_set():
        try:
            if database.get_db() is None:
                await database.connect_db()
            db = database.get_db()
            if db is None:
                logger.error("worker: database unavailable; will retry")
            else:
                await tracker.run_once(db, trigger="worker")
        except Exception:
            logger.exception("worker: tracker pass failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=tick)
        except asyncio.TimeoutError:
            pass
    await database.close_db()
    logger.info("worker stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
