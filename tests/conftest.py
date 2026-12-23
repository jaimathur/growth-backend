"""Tests run against a real MySQL 8 database: DB_* settings, database DB_NAME_TEST.

The database is wiped between tests, so its name must end in "_test".
"""

import os

TEST_DB = os.environ.get("DB_NAME_TEST", "pennywise_test")
if not TEST_DB.endswith("_test"):
    raise SystemExit("DB_NAME_TEST must end in _test: the tests wipe it")

# Before the app is imported: it reads its settings at import time.
os.environ.update(
    DB_NAME=TEST_DB,
    JWT_SECRET="test-secret-test-secret-test-secret-test",
    JWT_SECRET_PREVIOUS="",
    EXPOSE_DOCS="false",
    ALLOW_REGISTRATION="true",
    CLIENT_IP_HEADER="X-Test-IP",
    LOG_LEVEL="WARNING",
    DB_POOL_SIZE="10",
)
for name in ("LOGIN", "REGISTER"):
    for key in [k for k in os.environ if k.startswith(f"{name}_")]:
        del os.environ[key]

import pytest
from fastapi.testclient import TestClient

from app.cli import migrate
from app.config import get_settings
from app.db import transaction
from app.main import app

PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    migrate.run()


@pytest.fixture(autouse=True)
def _clean(_schema):
    with transaction() as db, db.cursor() as cur:
        for sql in (
            "DELETE FROM transactions",
            "DELETE FROM categories WHERE user_id IS NOT NULL",
            "DELETE FROM users",
            "DELETE FROM revoked_tokens",
            "DELETE FROM rate_limits",
        ):
            cur.execute(sql)


@pytest.fixture
def settings(monkeypatch):
    """Change settings for one test: settings(allow_registration=False)."""

    def change(**values):
        for k, v in values.items():
            monkeypatch.setattr(get_settings(), k, v)

    return change


@pytest.fixture
def client():
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


class User:
    def __init__(self, client, email, ip):
        self.client, self.email, self.ip = client, email, ip
        r = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": PASSWORD, "full_name": "Test User"},
            headers={"X-Test-IP": ip},
        )
        assert r.status_code == 201, r.text
        self.id = r.json()["user"]["id"]
        self.token = r.json()["access_token"]

    def call(self, method, path, **kw):
        headers = {"Authorization": f"Bearer {self.token}", "X-Test-IP": self.ip}
        return self.client.request(method, f"/api/v1{path}", headers=headers, **kw)

    def category(self, name="Food", type_="Expense"):
        rows = self.call("GET", "/categories", params={"type": type_}).json()
        return next(c["id"] for c in rows if c["name"] == name)

    def add(self, **over):
        body = {
            "title": "Lunch", "amount": "120.50", "type": "Expense",
            "category_id": self.category(), "payment_method": "UPI", "date": "2026-11-10",
        } | over
        return self.call("POST", "/transactions", json=body)


@pytest.fixture
def make_user(client):
    count = 0

    def make():
        nonlocal count
        count += 1
        return User(client, f"user{count}@example.com", f"10.0.0.{count}")

    return make


@pytest.fixture
def user(make_user):
    return make_user()
