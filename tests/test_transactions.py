from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest


def test_crud(user):
    t = user.add().json()
    assert (t["amount"], t["version"], t["category"]["name"]) == (120.5, 1, "Food")
    path = f"/transactions/{t['id']}"
    r = user.call("PATCH", path, json={"title": "Dinner"})
    assert (r.json()["title"], r.json()["amount"], r.json()["version"]) == ("Dinner", 120.5, 2)
    assert user.call("DELETE", path).status_code == 204
    assert user.call("GET", path).status_code == 404


def test_other_users_data_is_invisible(user, make_user):
    other = make_user()
    path = f"/transactions/{user.add().json()['id']}"
    cat = user.call("POST", "/categories", json={"name": "Pets", "type": "Expense"}).json()["id"]
    body = {
        "title": "x", "amount": "1", "type": "Expense", "category_id": other.category(),
        "payment_method": "UPI", "date": "2026-11-10",
    }
    assert other.call("GET", path).status_code == 404
    assert other.call("PATCH", path, json={"title": "x"}).status_code == 404
    assert other.call("PUT", path, json=body).status_code == 404
    assert other.call("DELETE", path).status_code == 404
    assert other.add(category_id=cat).status_code == 422
    assert other.call("PATCH", f"/categories/{cat}", json={"name": "x"}).status_code == 404
    assert other.call("DELETE", f"/categories/{cat}").status_code == 404


def test_type_must_match_category(user):
    assert user.add(type="Income").status_code == 422


def test_null_is_refused(user):
    path = f"/transactions/{user.add().json()['id']}"
    assert user.call("PATCH", path, json={"title": None}).status_code == 422


@pytest.mark.parametrize("day", ["0001-01-01", "1969-12-31", "9999-12-31"])
def test_implausible_dates_are_refused(user, day):
    assert user.add(date=day).status_code == 422
    path = f"/transactions/{user.add().json()['id']}"
    assert user.call("PATCH", path, json={"date": day}).status_code == 422


def test_near_future_date_is_allowed(user):
    assert user.add(date=str(date.today() + timedelta(days=30))).status_code == 201


@pytest.mark.parametrize("amount", ["0", "-1", "NaN", "1.234", "99999999999"])
def test_bad_amounts(user, amount):
    assert user.add(amount=amount).status_code == 422


def test_stale_version_is_refused(user):
    t = user.add().json()
    path = f"/transactions/{t['id']}"
    assert user.call("PATCH", path, json={"title": "First", "version": 1}).status_code == 200
    r = user.call("PATCH", path, json={"title": "Second", "version": 1})
    assert r.status_code == 409
    body = {
        "title": "Third", "amount": "5", "type": "Expense", "category_id": t["category"]["id"],
        "payment_method": "Cash", "date": "2026-11-10",
    }
    assert user.call("PUT", path, json=body | {"version": 1}).status_code == 409
    assert user.call("GET", path).json()["title"] == "First"
    assert user.call("PUT", path, json=body).status_code == 200  # version stays optional


def test_parallel_edits_of_different_fields_both_survive(user):
    for i in range(1, 16):
        path = f"/transactions/{user.add().json()['id']}"
        edits = [{"title": f"T{i}"}, {"amount": str(i)}, {"payment_method": "Cash"}]
        with ThreadPoolExecutor(3) as ex:
            codes = list(ex.map(lambda e, p=path: user.call("PATCH", p, json=e).status_code, edits))
        t = user.call("GET", path).json()
        assert codes == [200] * 3
        assert (t["title"], t["amount"], t["payment_method"]) == (f"T{i}", i, "Cash")


def test_search_treats_wildcards_literally(user):
    user.add(title="100% juice")
    user.add(title="100 rupees")
    r = user.call("GET", "/transactions", params={"q": "100%"})
    assert [t["title"] for t in r.json()["items"]] == ["100% juice"]


@pytest.mark.parametrize(
    "params", [{"page": 10**18, "page_size": 100}, {"date_from": "2026-02-01", "date_to": "2026-01-01"}]
)
def test_bad_listing_params(user, params):
    assert user.call("GET", "/transactions", params=params).status_code == 422


def test_categories(user):
    new = {"name": "Pets", "type": "Expense"}
    cat = user.call("POST", "/categories", json=new).json()
    assert user.call("POST", "/categories", json=new).status_code == 409
    second = user.call("POST", "/categories", json={"name": "Garden", "type": "Expense"}).json()
    assert user.call("PATCH", f"/categories/{second['id']}", json={"name": "Pets"}).status_code == 409
    assert user.call("PATCH", f"/categories/{second['id']}", json={"name": "Yard"}).json()["name"] == "Yard"
    assert user.call("PATCH", f"/categories/{user.category()}", json={"name": "x"}).status_code == 403
    user.add(category_id=cat["id"])
    assert user.call("DELETE", f"/categories/{cat['id']}").status_code == 409
    assert user.call("DELETE", f"/categories/{second['id']}").status_code == 204
