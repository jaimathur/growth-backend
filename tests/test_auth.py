from concurrent.futures import ThreadPoolExecutor

import jwt
import pytest

from app.config import get_settings
from app.db import transaction
from app.security import create_access_token

from .conftest import PASSWORD


def login(client, email, password=PASSWORD, ip="10.9.0.1"):
    return client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}, headers={"X-Test-IP": ip}
    )


def test_register_login_me(client, user):
    r = login(client, user.email.upper())
    assert r.status_code == 200
    assert user.call("GET", "/auth/me").json()["email"] == user.email


def test_duplicate_email(client, user):
    r = client.post(
        "/api/v1/auth/register", json={"email": user.email, "password": PASSWORD, "full_name": "X"}
    )
    assert r.status_code == 409


def test_registration_can_be_disabled(client, settings):
    settings(allow_registration=False)
    r = client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": PASSWORD, "full_name": "X"}
    )
    assert r.status_code == 403


def test_disabled_account(client, user):
    with transaction() as db, db.cursor() as cur:
        cur.execute("UPDATE users SET is_active = 0 WHERE id = %s", (user.id,))
    assert user.call("GET", "/auth/me").status_code == 401
    assert login(client, user.email).status_code == 403


# --- throttling ---


def test_wrong_passwords_are_throttled(client, user):
    codes = [login(client, user.email, "wrong").status_code for _ in range(7)]
    assert codes == [401] * 5 + [429] * 2
    r = login(client, user.email)
    assert r.status_code == 429  # even the right password, or guessing would still pay off
    assert 0 < int(r.headers["Retry-After"]) <= 900
    assert login(client, user.email, ip="10.9.0.2").status_code == 200  # the owner, elsewhere


def test_parallel_guesses_do_not_slip_through(client, user):
    with ThreadPoolExecutor(20) as ex:
        codes = list(ex.map(lambda _: login(client, user.email, "wrong").status_code, range(20)))
    assert codes.count(401) == 5
    assert codes.count(429) == 15


def test_one_address_cannot_spray_many_accounts(client):
    codes = [login(client, f"nobody{i}@example.com", "wrong").status_code for i in range(32)]
    assert codes == [401] * 30 + [429] * 2


def test_many_addresses_cannot_guess_one_account(client, user, settings):
    settings(login_max_per_account=6)
    codes = [login(client, user.email, "wrong", ip=f"10.9.1.{i}").status_code for i in range(8)]
    assert codes == [401] * 6 + [429] * 2


def test_ipv6_is_limited_per_network(client, user):
    codes = [login(client, user.email, "wrong", ip=f"2001:db8::{i}").status_code for i in range(1, 7)]
    assert codes == [401] * 5 + [429]


def test_successful_logins_are_not_counted(client, user):
    assert {login(client, user.email).status_code for _ in range(35)} == {200}


def test_limit_expires(client, user):
    for _ in range(6):
        r = login(client, user.email, "wrong")
    assert r.status_code == 429
    with transaction() as db, db.cursor() as cur:
        cur.execute("UPDATE rate_limits SET expires_at = UTC_TIMESTAMP() - INTERVAL 1 SECOND")
    assert login(client, user.email).status_code == 200


def test_registration_flood(client):
    def register(i):
        return client.post(
            "/api/v1/auth/register",
            json={"email": f"flood{i}@example.com", "password": PASSWORD, "full_name": "X"},
        ).status_code

    with ThreadPoolExecutor(30) as ex:
        codes = list(ex.map(register, range(30)))
    assert sorted(codes) == [201] * 10 + [429] * 20


# --- tokens ---


def test_logout_revokes_only_this_token(client, user):
    other = login(client, user.email).json()["access_token"]
    assert user.call("POST", "/auth/logout").status_code == 204
    assert user.call("GET", "/auth/me").status_code == 401
    user.token = other
    assert user.call("GET", "/auth/me").status_code == 200


def test_logout_everywhere(client, user):
    other = login(client, user.email).json()["access_token"]
    assert user.call("POST", "/auth/logout-all").status_code == 204
    assert user.call("GET", "/auth/me").status_code == 401
    user.token = other
    assert user.call("GET", "/auth/me").status_code == 401
    user.token = login(client, user.email).json()["access_token"]
    assert user.call("GET", "/auth/me").status_code == 200


def test_secret_rotation(user, settings):
    old = get_settings().jwt_secret
    settings(jwt_secret="a-brand-new-secret-a-brand-new-secret-123")
    assert user.call("GET", "/auth/me").status_code == 401
    settings(jwt_secret_previous=old)
    assert user.call("GET", "/auth/me").status_code == 200


@pytest.mark.parametrize("kind", ["none", "wrong_key", "expired", "garbage", "missing"])
def test_bad_tokens(client, user, settings, kind):
    claims = jwt.decode(user.token, options={"verify_signature": False})
    if kind == "none":
        user.token = jwt.encode(claims, None, algorithm="none")
    elif kind == "wrong_key":
        user.token = jwt.encode(claims, "x" * 40, algorithm="HS256")
    elif kind == "expired":
        user.token = jwt.encode(claims | {"exp": 1}, get_settings().jwt_secret, algorithm="HS256")
    elif kind == "garbage":
        user.token = "abc"
    r = client.get("/api/v1/auth/me") if kind == "missing" else user.call("GET", "/auth/me")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"


def test_token_from_before_versions_still_works(user):
    claims = jwt.decode(create_access_token(user.id, "user", 0)[0], options={"verify_signature": False})
    del claims["ver"]
    user.token = jwt.encode(claims, get_settings().jwt_secret, algorithm="HS256")
    assert user.call("GET", "/auth/me").status_code == 200


# --- export and deletion ---


def test_export(user, make_user):
    user.call("POST", "/categories", json={"name": "Pets", "type": "Expense"})
    user.add(title="Mine")
    make_user().add(title="Someone else's")
    data = user.call("GET", "/auth/export").json()
    assert data["user"]["email"] == user.email
    assert "password_hash" not in data["user"]
    assert [c["name"] for c in data["categories"]] == ["Pets"]
    assert [t["title"] for t in data["transactions"]] == ["Mine"]


def test_delete_account_with_own_category_in_use(client, user, make_user):
    other = make_user()
    other.add()
    cat = user.call("POST", "/categories", json={"name": "Pets", "type": "Expense"}).json()["id"]
    assert user.add(category_id=cat).status_code == 201

    assert user.call("POST", "/auth/delete-account", json={"password": "wrong"}).status_code == 422
    assert user.call("GET", "/auth/me").status_code == 200

    assert user.call("POST", "/auth/delete-account", json={"password": PASSWORD}).status_code == 204
    assert user.call("GET", "/auth/me").status_code == 401
    assert login(client, user.email).status_code == 401
    with transaction() as db, db.cursor() as cur:
        for table in ("transactions", "categories"):
            cur.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE user_id = %s", (user.id,))
            assert cur.fetchone()["n"] == 0
    assert other.call("GET", "/transactions").json()["total"] == 1
