import pytest


def test_summary(user):
    user.add(amount="300", date="2026-10-31")
    user.add(amount="100")
    user.add(amount="300", category_id=user.category("Bills"))
    user.add(amount="1000", type="Income", category_id=user.category("Salary", "Income"))
    s = user.call("GET", "/dashboard/summary", params={"month": "2026-11"}).json()
    assert (s["income"], s["expense"], s["balance"], s["savings_rate"]) == (1000, 400, 600, 60.0)
    assert s["all_time_balance"] == 300
    assert s["transaction_count"] == 3
    assert s["top_expense_category"]["name"] == "Bills"
    assert [c["percentage"] for c in s["expense_by_category"]] == [75.0, 25.0]


def test_empty_month(user):
    s = user.call("GET", "/dashboard/summary").json()
    assert (s["income"], s["savings_rate"], s["top_expense_category"]) == (0, 0, None)


def test_cashflow_is_zero_filled_across_years(user):
    user.add(date="2026-01-15")
    r = user.call("GET", "/dashboard/cashflow", params={"months": 3, "end_month": "2026-02"})
    assert r.json()["months"] == [
        {"month": "2025-12", "income": 0, "expense": 0},
        {"month": "2026-01", "income": 0, "expense": 120.5},
        {"month": "2026-02", "income": 0, "expense": 0},
    ]


@pytest.mark.parametrize(
    "url",
    [
        "/dashboard/summary?month=0000-01",
        "/dashboard/summary?month=9999-12",
        "/dashboard/cashflow?months=24&end_month=0001-06",
        "/dashboard/cashflow?end_month=9999-12",
    ],
)
def test_extreme_months_do_not_crash(user, url):
    assert user.call("GET", url).status_code == 422


@pytest.mark.parametrize("month", ["1970-01", "2100-12"])
def test_edges_of_the_allowed_range(user, month):
    assert user.call("GET", f"/dashboard/summary?month={month}").status_code == 200
    assert user.call("GET", f"/dashboard/cashflow?months=24&end_month={month}").status_code == 200
