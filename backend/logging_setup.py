"""Structured logging: one JSON object per line on stdout."""
import json
import logging
import sys
from datetime import datetime, timezone

from config import env

_STANDARD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname, "logger": record.name, "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD and not key.startswith("_"):
                out[key] = value
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str, ensure_ascii=False)


def setup_logging():
    """LOG_FORMAT=text keeps plain lines for local reading; anything else is JSON."""
    root = logging.getLogger()
    if getattr(root, "_smartbuyr", False):
        return
    handler = logging.StreamHandler(sys.stdout)
    if env("LOG_FORMAT").lower() == "text":
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    else:
        handler.setFormatter(JsonFormatter())
    root.handlers[:] = [handler]
    root.setLevel(env("LOG_LEVEL", "INFO").upper() if env("LOG_LEVEL", "INFO").upper() in logging._nameToLevel else "INFO")
    root._smartbuyr = True
