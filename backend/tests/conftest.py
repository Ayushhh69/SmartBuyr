"""
Shared test setup. Nothing here touches the network or a real MongoDB:
the app is used without its startup hook, so the database stays None unless
a test installs a fake.
"""
import os
import sys

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

for _name in ("ADMIN_TOKEN", "ALLOWED_ORIGINS", "CORS_ORIGINS", "SMTP_HOST", "SMTP_FROM"):
    os.environ.pop(_name, None)

from fastapi.testclient import TestClient  # noqa: E402

import database  # noqa: E402
from main import app  # noqa: E402


class FakeCursor:
    def __init__(self, docs):
        self.docs = list(docs)

    def sort(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    async def to_list(self, n=None):
        return list(self.docs)

    def __aiter__(self):
        async def gen():
            for d in self.docs:
                yield d
        return gen()


class FakeResult:
    deleted_count = 3
    inserted_id = "new-id"
    matched_count = 1


class FakeCollection:
    """Records every call; returns canned documents."""

    def __init__(self, find_one=None, find=()):
        self._find_one, self._find, self.calls = find_one, find, []

    def find(self, *args, **kwargs):
        self.calls.append(("find", args))
        return FakeCursor(self._find)

    async def _record(self, name, args):
        self.calls.append((name, args))
        return FakeResult()

    async def find_one(self, *args, **kwargs):
        self.calls.append(("find_one", args))
        return self._find_one

    async def insert_one(self, *args, **kwargs):
        return await self._record("insert_one", args)

    async def update_one(self, *args, **kwargs):
        return await self._record("update_one", args)

    async def replace_one(self, *args, **kwargs):
        return await self._record("replace_one", args)

    async def delete_many(self, *args, **kwargs):
        return await self._record("delete_many", args)

    def named(self, name):
        return [args for n, args in self.calls if n == name]


class FakeDB:
    def __init__(self, **collections):
        self._collections = collections

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._collections.setdefault(name, FakeCollection())


@pytest.fixture
def no_db(monkeypatch):
    monkeypatch.setattr(database, "db", None)


@pytest.fixture
def fake_db(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(database, "db", db)
    return db


@pytest.fixture
def client():
    # No "with": the startup hook (which would try to reach MongoDB) never runs.
    return TestClient(app)
