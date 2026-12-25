"""Environment helpers shared by the backend. Nothing here reads a .env file."""
import os


def env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def env_int(name: str, default: int) -> int:
    try:
        return int(env(name) or default)
    except ValueError:
        return default


def env_flag(name: str, default: bool = False) -> bool:
    v = env(name).lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def on_vercel() -> bool:
    return bool(env("VERCEL") or env("VERCEL_ENV"))


def is_production() -> bool:
    return on_vercel() or env("APP_ENV").lower() in ("production", "prod")


def fixture_enabled() -> bool:
    """
    The fixture price source exists for tests only. It needs APP_ENV=test AND
    SMARTBUYR_FIXTURE_PROVIDER=1, and is refused on Vercel and whenever
    APP_ENV says production, so a production deployment cannot turn it on.
    """
    return (env("APP_ENV").lower() == "test"
            and env("SMARTBUYR_FIXTURE_PROVIDER") == "1"
            and not on_vercel())


def app_url() -> str:
    return env("APP_URL").rstrip("/")


# Browser origins allowed to call the API. ALLOWED_ORIGINS (comma separated) replaces
# the default list; CORS_ORIGINS adds to whichever list is in use.
DEFAULT_ORIGINS = [
    "https://smart-buyr-vssa.vercel.app",
    "http://localhost:5173", "http://localhost:5174", "http://localhost:5175",
    "http://127.0.0.1:5173", "http://127.0.0.1:5174", "http://127.0.0.1:5175",
]


def _origins(name: str) -> list:
    return [o.strip().rstrip("/") for o in os.getenv(name, "").split(",") if o.strip()]


def allowed_origins() -> list:
    origins = (_origins("ALLOWED_ORIGINS") or DEFAULT_ORIGINS) + _origins("CORS_ORIGINS")
    return list(dict.fromkeys(origins))
