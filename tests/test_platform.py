import json
import logging
import socket
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx
import pymysql
import pytest
import uvicorn

from app import db as db_module
from app.cli import export_openapi, seed_demo
from app.db import get_pool, transaction
from app.main import app, create_app
from app.repositories import users as users_repo


def test_headers_and_request_id(client):
    r = client.get("/api/v1/health", headers={"X-Request-ID": "abcdef123456"})
    assert r.status_code == 200
    assert r.headers["X-Request-ID"] == "abcdef123456"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]
    assert "max-age" in r.headers["Strict-Transport-Security"]
    r = client.get("/api/v1/health", headers={"X-Request-ID": 'bad" id'})
    assert r.headers["X-Request-ID"] != 'bad" id'


def test_docs_are_private_unless_enabled(client, settings):
    assert {client.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")} == {404}
    settings(expose_docs=True)
    from fastapi.testclient import TestClient

    assert TestClient(create_app()).get("/docs").status_code == 200


def test_cors(client):
    ok = client.get("/api/v1/auth/me", headers={"Origin": "http://localhost:5173"})
    assert ok.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    bad = client.get("/api/v1/auth/me", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in bad.headers


def test_unexpected_error_is_a_clean_500(client, user, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("secret detail")

    monkeypatch.setattr("app.repositories.categories.list_visible", boom)
    r = client.get(
        "/api/v1/categories",
        headers={"Authorization": f"Bearer {user.token}", "Origin": "http://localhost:5173"},
    )
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error"}
    assert r.headers["Access-Control-Allow-Origin"]  # otherwise the browser hides the response


def test_failed_login_is_logged_without_the_address(client, user):
    records = []
    handler = logging.Handler()
    handler.emit = records.append
    log = logging.getLogger("pennywise.security")
    log.addHandler(handler)
    try:
        client.post("/api/v1/auth/login", json={"email": user.email, "password": "wrong"})
    finally:
        log.removeHandler(handler)
    [r] = [r for r in records if r.getMessage() == "login_failed"]
    assert user.email not in json.dumps(r.fields)


def test_exhausted_pool_is_503(client, settings):
    settings(db_pool_timeout_seconds=0.1)
    pool = get_pool()
    held = [pool.acquire() for _ in range(10)]
    try:
        r = client.get("/api/v1/health")
    finally:
        for conn in held:
            pool.release(conn)
    assert r.status_code == 503
    assert r.headers["Retry-After"]
    assert client.get("/api/v1/health").status_code == 200


@pytest.mark.parametrize("code", [2003, 1045])  # refused, bad credentials
def test_database_down_is_503(client, monkeypatch, code):
    def refuse(*_a, **_k):
        raise pymysql.OperationalError(code, "no")

    db_module.close_pool()
    monkeypatch.setattr(db_module, "connect", refuse)
    assert client.get("/api/v1/health").status_code == 503


def test_a_failed_block_is_rolled_back(user):
    with pytest.raises(ZeroDivisionError), transaction() as db:
        users_repo.revoke_all_tokens(db, user.id)
        _ = 1 / 0
    assert user.call("GET", "/auth/me").status_code == 200


def test_100_concurrent_users_do_not_stall_the_server(user):
    """Regression test for the report's load-test failure (P1). Needs a real server."""
    for _ in range(3):
        user.add()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)

    def visit(_):
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1",
            headers={"Authorization": f"Bearer {user.token}"}, timeout=30, trust_env=False,
        ) as c:
            paths = ["/transactions", "/dashboard/summary", "/categories"] * 3
            return [c.get(p).status_code for p in paths]

    try:
        with ThreadPoolExecutor(100) as ex:
            codes = Counter(code for result in ex.map(visit, range(100)) for code in result)
    finally:
        server.should_exit = True
        thread.join(10)
    assert codes == {200: 900}


def test_openapi_file_is_current():
    assert export_openapi.SPEC_FILE.read_text(encoding="utf-8") == export_openapi.render(), (
        "The API changed: run `python -m app.cli.export_openapi` and tell the frontend"
    )


def test_seed_demo_can_be_reset(capsys):
    assert seed_demo.run() is True
    assert seed_demo.run() is False
    assert seed_demo.run(reset=True) is True
    assert "60 transactions" in capsys.readouterr().out
