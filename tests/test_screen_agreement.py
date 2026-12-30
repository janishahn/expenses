from calendar import monthrange
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from expenses.core import clock
from expenses.core.periods import add_months
from expenses.db.models import User
from expenses.db.session import Base
from expenses.schemas.reports import ReportOptions
from expenses.services.recurring_rules import RecurringRuleService
from expenses.services.reports import ReportService

KEPT_TABLES = {"users", "auth_sessions"}
ROLES = {
    "expense": ("expense", False),
    "income": ("income", False),
    "reimbursement": ("income", True),
}
SECTIONS = ["summary", "category_breakdown", "trend", "recent_transactions"]
EVEN_INTERVALS = [("month", count) for count in (1, 2, 3, 4, 6, 12)] + [("year", 1)]


def _month(day):
    return day.replace(day=1)


def _month_end(day):
    return day.replace(day=monthrange(day.year, day.month)[1])


def _label(day):
    return f"{day:%Y-%m}"


class Ledger:
    def __init__(self, client, headers, session, monkeypatch, now):
        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) if tz is UTC else now.replace(tzinfo=tz)

        monkeypatch.setattr(clock, "datetime", FixedClock)
        session.rollback()
        for table in reversed(Base.metadata.sorted_tables):
            if table.name not in KEPT_TABLES:
                session.execute(table.delete())
        session.commit()
        self.client, self.headers, self.session = client, headers, session
        self.now, self.today = now, now.date()
        self.user_id = session.query(User.id).scalar()
        self.reports = ReportService(session, self.user_id)
        self.categories = {
            kind: [
                self.send("post", "/api/categories", name=name, type=kind, order=0)[
                    "id"
                ]
                for name in names
            ]
            for kind, names in {
                "expense": ("Food", "Home"),
                "income": ("Pay", "Other"),
            }.items()
        }
        self.tag = self.send("post", "/api/tags", name="Set aside")["id"]
        self.hidden = False
        self.entries: list[tuple[int, dict]] = []
        self.allocations: list[int] = []
        self.answers: dict[tuple, dict] = {}

    def send(self, method, path, **body):
        kwargs = {"json": body} if method != "delete" else {}
        response = getattr(self.client, method)(path, headers=self.headers, **kwargs)
        assert response.status_code < 500, (path, response.text)
        return response.json() if response.status_code == 200 else None

    def get(self, path, **params):
        key = (path, *params.items())
        if key not in self.answers:
            response = self.client.get(path, params=params)
            assert response.status_code == 200, (path, params, response.text)
            self.answers[key] = response.json()
        return self.answers[key]

    def category(self, kind, index):
        return self.categories[kind][index % len(self.categories[kind])]

    def entry_body(self, role, day, cents, category, hour, tagged):
        kind, reimbursement = ROLES[role]
        return {
            "date": day.isoformat(),
            "occurred_at": datetime.combine(day, time(hour)).isoformat(),
            "type": kind,
            "is_reimbursement": reimbursement,
            "amount_cents": cents,
            "category_id": self.category(kind, category),
            "title": role,
            "tags": ["Set aside"] if tagged else [],
        }

    def apply(self, step):
        self.answers.clear()
        match step:
            case ("add", *entry):
                body = self.entry_body(*entry)
                created = self.send("post", "/api/transactions", **body)
                assert created is not None
                self.entries.append((created["id"], body))
            case ("edit", index, *entry) if self.entries:
                index %= len(self.entries)
                txn_id, _ = self.entries[index]
                body = self.entry_body(*entry)
                if self.send("put", f"/api/transactions/{txn_id}", **body):
                    self.entries[index] = (txn_id, body)
            case ("delete", index) if self.entries:
                txn_id, _ = self.entries[index % len(self.entries)]
                self.send("delete", f"/api/transactions/{txn_id}")
            case ("restore", index) if self.entries:
                txn_id, _ = self.entries[index % len(self.entries)]
                self.send("post", f"/api/transactions/{txn_id}/restore")
            case ("allocate", source, target, cents):
                sources = [row for row in self.entries if row[1]["is_reimbursement"]]
                targets = [row for row in self.entries if row[1]["type"] == "expense"]
                if not sources or not targets:
                    return
                source_id, paid = sources[source % len(sources)]
                target_id, cost = targets[target % len(targets)]
                created = self.send(
                    "post",
                    f"/api/reimbursements/{source_id}/allocations",
                    expense_transaction_id=target_id,
                    amount_cents=min(cents, paid["amount_cents"], cost["amount_cents"]),
                )
                if created:
                    self.allocations.append(created["allocation_id"])
            case ("unallocate", index) if self.allocations:
                allocation_id = self.allocations[index % len(self.allocations)]
                self.send("delete", f"/api/reimbursements/allocations/{allocation_id}")
            case ("hide tag", hidden):
                self.send(
                    "put",
                    f"/api/tags/{self.tag}",
                    name="Set aside",
                    is_hidden_from_budget=hidden,
                )
                self.hidden = hidden
            case ("budget", scope, day, cents):
                self.send(
                    "post",
                    "/api/budgets/templates/apply-from",
                    frequency="monthly",
                    category_id=self.scope(scope),
                    amount_cents=cents,
                    starts_on=_month(day).isoformat(),
                )
            case ("override", scope, day, cents):
                self.send(
                    "post",
                    "/api/budgets/overrides",
                    year=day.year,
                    month=day.month,
                    category_id=self.scope(scope),
                    amount_cents=cents,
                )
            case ("merge", kind, index):
                self.send(
                    "post",
                    "/api/categories/merge",
                    source_category_id=self.category(kind, index),
                    target_category_id=self.category(kind, index + 1),
                )
            case ("balance", day, cents):
                as_of = min(datetime.combine(day, time(12)), self.now)
                assert self.send(
                    "post",
                    "/api/settings/balance-anchors",
                    as_of_at=as_of.isoformat(),
                    balance_cents=cents,
                )
            case ("rule", kind, day, cents, category, (unit, count)):
                self.add_rule(kind, day, cents, category, unit, count)

    def scope(self, index):
        return [None, *self.categories["expense"]][index % 3]

    def add_rule(self, kind, day, cents, category, unit, count):
        created = self.send(
            "post",
            "/api/recurring",
            name=f"{kind} {cents}",
            type=kind,
            amount_cents=cents,
            category_id=self.category(kind, category),
            anchor_date=day.isoformat(),
            next_occurrence=day.isoformat(),
            interval_unit=unit,
            interval_count=count,
        )
        assert created is not None
        RecurringRuleService(self.session, self.user_id).catch_up_all()
        self.session.commit()
        return created["id"]

    def transactions(self, start, end):
        return self.get(
            "/api/transactions",
            period="custom",
            start=start.isoformat(),
            end=end.isoformat(),
            limit=1000,
        )["items"]

    def report(self, start, end):
        self.session.expire_all()
        return self.reports.gather_data(
            ReportOptions(
                start=start, end=end, sections=SECTIONS, show_running_balance=True
            )
        )


class Figures:
    def __init__(self):
        self.values = defaultdict(dict)

    def add(self, quantity, screen, cents):
        self.values[quantity][screen] = cents

    def add_categories(self, categories, quantity, screen, rows):
        cents = dict(rows)
        for category in categories:
            self.add((*quantity, category), screen, cents.get(category, 0))
        self.add(quantity, f"{screen} by category", sum(cents.values()))

    def check(self):
        assert {
            quantity: screens
            for quantity, screens in self.values.items()
            if len(set(screens.values())) > 1
        } == {}


def _is_income(item):
    return item["type"] == "income" and not item["is_reimbursement"]


def _by_category(items, kind):
    totals = defaultdict(int)
    for item in items:
        if item["type"] == kind and (kind == "expense" or _is_income(item)):
            totals[item["category"]["id"]] += item["net_amount_cents"]
    return totals


def _compare_range(ledger, figures, start, end):
    params = {
        "period": "custom",
        "start": start.isoformat(),
        "end": end.isoformat(),
    }
    if start.day == 1 and end == _month_end(start) and start <= ledger.today:
        figures.add(
            ("recurring spending", _label(start)),
            "insights",
            ledger.get("/api/insights", **params)["recurring_cents"],
        )
    items = ledger.transactions(start, end)
    dashboard = ledger.get("/api/dashboard", **params)
    insights = ledger.get("/api/insights", **params)
    summary = ledger.get("/api/transactions/summary", **params)
    categories = ledger.get("/api/categories", **params)["categories"]
    report = ledger.report(start, end)
    for kind, total, plural in (
        ("expense", "expense_cents", "expenses"),
        ("income", "income_cents", "income"),
    ):
        ids = ledger.categories[kind]
        quantity = (plural, start, end)
        figures.add_categories(
            ids, quantity, "transactions", _by_category(items, kind).items()
        )
        figures.add(quantity, "transactions summary", summary[total])
        figures.add(quantity, "dashboard", dashboard["kpis"][plural])
        figures.add(quantity, "insights", insights[total])
        figures.add(quantity, "report", report["summary"][f"total_{plural}"])
        figures.add_categories(
            ids,
            quantity,
            "categories",
            [(row["id"], row[total]) for row in categories if row["type"] == kind],
        )
        for screen, rows in (
            ("dashboard", dashboard["donut"].get(f"{kind}_breakdown") or []),
            ("insights", insights[f"{kind}_breakdown"]),
        ):
            figures.add_categories(
                ids,
                quantity,
                screen,
                [(row["category_id"], row["amount_cents"]) for row in rows],
            )
    figures.add_categories(
        ledger.categories["expense"],
        ("expenses", start, end),
        "report",
        [(row["id"], row["amount_cents"]) for row in report["category_breakdown"]],
    )
    figures.add(
        ("expenses", start, end),
        "report trend",
        sum(point["amount_cents"] for point in report["trend"]),
    )
    if dashboard["deltas"] and end < ledger.today:
        window = dashboard["comparison_period"]
        previous = ledger.get(
            "/api/dashboard",
            period="custom",
            start=window["start"],
            end=window["end"],
        )
        for name in ("expenses", "income", "balance"):
            figures.add(
                (name, window["start"], window["end"], "before"),
                "dashboard",
                previous["kpis"][name],
            )
            figures.add(
                (name, window["start"], window["end"], "before"),
                "dashboard change",
                dashboard["kpis"][name] - dashboard["deltas"][name],
            )


def _dashboard_chart(ledger):
    return {
        band["month"]: band
        for band in ledger.get(
            "/api/category-breakdown", view="monthly", period="this_month", months=12
        )["months"]
    }


def _compare_every_month(ledger, figures):
    current = _month(ledger.today)
    months = [add_months(current, offset) for offset in range(-12, 1)]
    items = ledger.transactions(months[0], _month_end(current))
    by_month = defaultdict(list)
    for item in items:
        by_month[item["date"][:7]].append(item)
    bands = _dashboard_chart(ledger)
    split = {
        row["month"]: row for row in ledger.get("/api/insights/recurring-split")["rows"]
    }
    for kind, plural in (("expense", "expenses"), ("income", "income")):
        grid = ledger.get("/api/insights/month-grid", kind=kind)
        for index, label in enumerate(grid["months"]):
            quantity = (plural, label)
            figures.add_categories(
                ledger.categories[kind],
                quantity,
                "transactions",
                _by_category(by_month[label], kind).items(),
            )
            figures.add_categories(
                ledger.categories[kind],
                quantity,
                "month grid",
                [(row["id"], row["values_cents"][index]) for row in grid["rows"]],
            )
    for month in months:
        label = _label(month)
        figures.add(
            ("recurring spending", label),
            "recurring split",
            split[label]["recurring_cents"],
        )
        rollup = ledger.reports.metrics_service.totals(
            ledger.reports.gather_data(
                ReportOptions(start=month, end=_month_end(month), sections=[])
            )["period"]
        )
        figures.add(("expenses", label), "monthly rollup", rollup["expenses"])
        figures.add(("income", label), "monthly rollup", rollup["income"])
        figures.add(
            ("expenses", label),
            "recurring split",
            split[label]["recurring_cents"] + split[label]["other_cents"],
        )
        if label in bands:
            figures.add_categories(
                ledger.categories["expense"],
                ("expenses", label),
                "dashboard chart",
                [
                    (row["category_id"], row["amount_cents"])
                    for row in bands[label]["segments"]
                ],
            )
            figures.add(
                ("expenses", label), "dashboard chart", bands[label]["total_cents"]
            )


def _compare_budgets(ledger, figures, month):
    label = _label(month)
    through = min(_month_end(month), ledger.today)
    spent = defaultdict(int)
    if through >= month:
        for item in ledger.transactions(month, through):
            hidden = ledger.hidden and item["tags"]
            if item["type"] == "expense" and not hidden:
                spent[None] += item["net_amount_cents"]
                spent[item["category"]["id"]] += item["net_amount_cents"]
    period = {
        "period": "custom",
        "start": month.isoformat(),
        "end": _month_end(month).isoformat(),
    }
    dashboard = ledger.get("/api/dashboard", **period)
    insights = ledger.get("/api/insights", **period)
    budgets = ledger.get("/api/budgets", month=label)
    history = {
        row["category_id"]: next(
            (cell for cell in row["cells"] if cell["month"] == label), None
        )
        for row in ledger.get("/api/insights/budget-history")["rows"]
    }

    def add(scope, screen, **cents):
        for name, value in cents.items():
            figures.add((f"budget {name}", label, scope), screen, value)

    amounts = {
        row["scope_category_id"]: row["amount_cents"] for row in budgets["budgets"]
    }
    for row in budgets["progress"]:
        scope = row["scope_category_id"]
        add(
            scope,
            "transactions",
            spent=spent[scope],
            remaining=amounts[scope] - spent[scope],
        )
        add(
            scope,
            "budgets",
            amount=amounts[scope],
            spent=row["spent_cents"],
            remaining=row["remaining_cents"],
            daily=row["daily_remaining_cents"],
            projected=row["projected_total_cents"],
        )
        progress = insights["budget_progress"]["null" if scope is None else str(scope)]
        add(
            scope,
            "insights",
            spent=progress["spent_cents"],
            remaining=progress["remaining_cents"],
        )
        burndown = ledger.get(
            "/api/budgets/burndown", month=label, scope=scope or "overall"
        )
        add(scope, "burndown", amount=burndown["budget_amount_cents"])
        if through >= month:
            add(
                scope,
                "burndown",
                spent=burndown["daily_series"][through.day - 1]["cumulative_cents"],
            )
        if cell := history.get(scope):
            add(
                scope,
                "budget history",
                amount=cell["budget_cents"],
                spent=cell["spent_cents"],
            )
    for row in insights["budget_effective"]:
        add(row["scope_category_id"], "insights", amount=row["amount_cents"])
    if None in amounts:
        pace = dashboard["budget_pace"]
        add(
            None,
            "dashboard",
            amount=pace["budget_cents"],
            spent=pace["spent_cents"],
            remaining=pace["remaining_cents"],
            daily=pace["daily_remaining_cents"],
            projected=pace["projected_cents"],
        )
    pulse = dashboard["category_budget_pulse"] or []
    assert {row["scope_category_id"] for row in pulse} == amounts.keys() - {None}
    for row in pulse:
        add(
            row["scope_category_id"],
            "dashboard",
            amount=row["amount_cents"],
            spent=row["spent_cents"],
            remaining=row["remaining_cents"],
        )

    year = ledger.get("/api/budgets", view="year", year=month.year)
    yearly = defaultdict(int)
    start = date(month.year, 1, 1)
    if ledger.today >= start:
        params = {"exclude_tags": ledger.tag} if ledger.hidden else {}
        to_date = ledger.get(
            "/api/dashboard",
            period="custom",
            start=start.isoformat(),
            end=min(ledger.today, date(month.year, 12, 31)).isoformat(),
            **params,
        )
        yearly.update(
            {
                row["category_id"]: row["amount_cents"]
                for row in to_date["donut"].get("expense_breakdown") or []
            }
        )
        yearly[None] = to_date["kpis"]["expenses"]
    yearly_spent = {
        row["scope_category_id"]: row["spent_cents"] for row in year["yearly_spent"]
    }
    for scope in (None, *ledger.categories["expense"]):
        figures.add(("year spent", month.year, scope), "dashboard", yearly[scope])
        figures.add(
            ("year spent", month.year, scope), "budgets", yearly_spent.get(scope, 0)
        )


def _compare_balances(ledger, figures, month):
    today, now = ledger.today, ledger.now
    history = ledger.get("/api/dashboard/balance-history", months=12)["months"]
    for point in history[:-1]:
        figures.add(
            ("balance", point["month"]), "balance history", point["balance_cents"]
        )
    for label, band in _dashboard_chart(ledger).items():
        if band["balance_cents"] is not None:
            figures.add(("balance", label), "dashboard chart", band["balance_cents"])
    quantity, end = ("balance", _label(month)), _month_end(month)
    report = ledger.report(month, end)
    figures.add(quantity, "report", report["summary"]["closing_balance"])
    if end < today:
        dashboard = ledger.get(
            "/api/dashboard",
            period="custom",
            start=month.isoformat(),
            end=end.isoformat(),
        )
        figures.add(quantity, "dashboard", dashboard["kpis"]["balance"])
    figures.add(
        ("balance", _label(add_months(month, -1))),
        "report",
        report["opening_balance_cents"],
    )

    for period in ("this_month", "all"):
        dashboard = ledger.get("/api/dashboard", period=period)
        figures.add(
            ("balance", "now"), f"dashboard {period}", dashboard["kpis"]["balance"]
        )
    if history:
        figures.add(("balance", "now"), "balance history", history[-1]["balance_cents"])
    later_today = sum(
        item["amount_cents"] if item["type"] == "income" else -item["amount_cents"]
        for item in ledger.transactions(today, today)
        if datetime.fromisoformat(item["occurred_at"]).replace(tzinfo=None) > now
    )
    figures.add(
        ("balance", "end of today"),
        "dashboard",
        dashboard["kpis"]["balance"] + later_today,
    )
    figures.add(
        ("balance", "end of today"),
        "forecast",
        ledger.get("/api/forecast", horizon=3)["start_balance_cents"],
    )
    figures.add(
        ("balance", "end of today"),
        "report",
        ledger.report(_month(today), today)["summary"]["closing_balance"],
    )


def _edge_days(today):
    months = [add_months(_month(today), offset) for offset in (-12, -11, -2, -1, 0, 1)]
    return [
        *(today + timedelta(days=offset) for offset in (0, -1, 1)),
        *(day for month in months for day in (month, _month_end(month))),
    ]


_cents = st.integers(0, 100_000) | st.sampled_from([10_000, 9_999, 1])
_moments = st.builds(
    datetime.combine,
    st.sampled_from(
        [
            date(2026, 12, 31),
            date(2027, 1, 1),
            date(2028, 2, 29),
            date(2027, 2, 28),
            date(2026, 11, 30),
        ]
    )
    | st.dates(date(2025, 1, 1), date(2029, 12, 31)),
    st.sampled_from([time(0), time(9), time(23, 59)]),
)


@st.composite
def _ledgers(draw):
    now = draw(_moments)
    days = st.sampled_from(_edge_days(now.date()))
    index = st.integers(0, 5)
    details = (
        days,
        _cents,
        st.integers(0, 1),
        st.sampled_from([0, 12, 23]),
        st.booleans(),
    )
    entry = (st.sampled_from(sorted(ROLES)), *details)
    add = st.tuples(st.just("add"), *entry)
    repaid = st.tuples(
        st.tuples(st.just("add"), st.just("expense"), *details),
        st.tuples(st.just("add"), st.just("reimbursement"), *details),
        st.tuples(st.just("allocate"), st.just(0), st.just(0), _cents),
    )
    rule = st.tuples(
        st.just("rule"),
        st.sampled_from(["expense", "income"]),
        days,
        _cents,
        st.integers(0, 1),
        st.sampled_from([*EVEN_INTERVALS, ("week", 1), ("day", 10)]),
    )
    budget = st.tuples(
        st.sampled_from(["budget", "override"]), st.integers(0, 2), days, _cents
    )
    change = st.one_of(
        add,
        rule,
        budget,
        st.tuples(st.just("edit"), index, *entry),
        st.tuples(st.just("delete"), index),
        st.tuples(st.just("restore"), index),
        st.tuples(st.just("allocate"), index, index, _cents),
        st.tuples(st.just("unallocate"), index),
        st.tuples(st.just("hide tag"), st.booleans()),
        st.tuples(
            st.just("merge"), st.sampled_from(["expense", "income"]), st.integers(0, 1)
        ),
        st.tuples(st.just("balance"), days, st.integers(-100_000, 100_000)),
    )
    return (
        now,
        [
            *draw(st.just(()) | repaid),
            *draw(st.lists(add, min_size=1, max_size=3)),
            *draw(st.lists(budget, max_size=2)),
        ],
        draw(st.lists(change, min_size=1, max_size=4)),
        draw(days),
        sorted(draw(st.tuples(days, days))),
    )


def _check_after_each_change(client, headers, session, ledger, compare):
    now, setup, changes, focus, period = ledger
    with pytest.MonkeyPatch.context() as monkeypatch:
        screens = Ledger(client, headers, session, monkeypatch, now)
        for step in setup:
            screens.apply(step)
        for step in (None, *changes):
            if step:
                screens.apply(step)
            figures = Figures()
            compare(screens, figures, _month(focus), *period)
            figures.check()


_property = settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


_NOVEMBER, _DECEMBER = date(2026, 11, 30), date(2026, 12, 1)


@example(
    ledger=(
        datetime(2026, 12, 31, 9),
        [
            ("add", "expense", _NOVEMBER, 8_000, 0, 12, False),
            ("add", "reimbursement", _DECEMBER, 3_000, 0, 12, False),
        ],
        [
            ("allocate", 0, 0, 3_000),
            ("delete", 0),
            ("edit", 1, "expense", _DECEMBER, 3_000, 0, 12, False),
            ("restore", 0),
            ("edit", 1, "reimbursement", _DECEMBER, 3_000, 0, 12, False),
        ],
        _NOVEMBER,
        (_NOVEMBER, _DECEMBER),
    )
)
@_property
@given(ledger=_ledgers())
def test_spending_and_income_agree_on_every_screen_after_each_change(
    api_client, csrf_headers, db_session, ledger
) -> None:
    def compare(screens, figures, month, start, end):
        _compare_every_month(screens, figures)
        _compare_range(screens, figures, month, _month_end(month))
        _compare_range(screens, figures, start, end)

    _check_after_each_change(api_client, csrf_headers, db_session, ledger, compare)


@example(
    ledger=(
        datetime(2026, 12, 31, 9),
        [
            ("add", "expense", date(2027, 1, 1), 5_000, 0, 12, False),
            ("budget", 0, _DECEMBER, 10_000),
            ("budget", 1, _DECEMBER, 10_000),
        ],
        [],
        date(2027, 1, 1),
        (_NOVEMBER, _DECEMBER),
    )
)
@_property
@given(ledger=_ledgers())
def test_budgets_agree_on_every_screen_after_each_change(
    api_client, csrf_headers, db_session, ledger
) -> None:
    def compare(screens, figures, month, _start, _end):
        _compare_budgets(screens, figures, month)

    _check_after_each_change(api_client, csrf_headers, db_session, ledger, compare)


@_property
@given(ledger=_ledgers())
def test_balances_agree_on_every_screen_after_each_change(
    api_client, csrf_headers, db_session, ledger
) -> None:
    def compare(screens, figures, month, _start, _end):
        _compare_balances(screens, figures, month)

    _check_after_each_change(api_client, csrf_headers, db_session, ledger, compare)


@st.composite
def _recurring(draw):
    now = draw(_moments)
    days = st.sampled_from([day for day in _edge_days(now.date()) if day <= now.date()])
    rule = st.tuples(days, _cents, st.integers(0, 1), st.sampled_from(EVEN_INTERVALS))
    return (
        now,
        draw(st.sampled_from(["expense", "income"])),
        draw(st.lists(rule, min_size=1, max_size=4)),
    )


@example(
    recurring=(
        datetime(2026, 12, 31, 9),
        "expense",
        [(date(2026, 1, 31), 10_000, 0, ("year", 1))],
    )
)
@_property
@given(recurring=_recurring())
def test_recurring_rules_cost_the_same_in_recurring_forecast_and_budgets(
    api_client, csrf_headers, db_session, recurring
) -> None:
    now, kind, rules = recurring
    figures = Figures()
    with pytest.MonkeyPatch.context() as monkeypatch:
        screens = Ledger(api_client, csrf_headers, db_session, monkeypatch, now)
        screens.apply(("budget", 0, screens.today, 10_000))
        for rule in rules:
            screens.add_rule(kind, *rule[:3], *rule[3])
        overview = screens.get("/api/recurring")
        forecast = screens.get("/api/forecast", horizon=12, mode="recurring")
        (budget,) = screens.get("/api/budgets")["progress"]

    yearly = defaultdict(int)
    for month in forecast["months"]:
        for row in month["breakdown"]["recurring_rules"]:
            yearly[row["rule_id"]] += row["amount_cents"]
    for rule in overview["rules"]:
        quantity = ("a year", rule["id"])
        figures.add(quantity, "recurring", rule["yearly_equivalent_cents"])
        figures.add(quantity, "forecast", yearly[rule["id"]])
        quantity = ("five years", rule["id"])
        figures.add(quantity, "recurring", rule["five_year_equivalent_cents"])
        figures.add(quantity, "forecast", yearly[rule["id"]] * 5)
    projected = sum(row["projected_expenses_cents"] for row in forecast["months"])
    stats = overview["stats"]
    figures.add("a year", "recurring", stats["total_yearly_expenses"])
    figures.add("a year", "forecast", projected)
    figures.add("five years", "recurring", stats["total_five_year_expenses"])
    figures.add("five years", "forecast", projected * 5)
    if kind == "expense":
        due = budget["projected_total_cents"] - budget["spent_cents"]
        figures.add("due this month", "budgets", due)
        figures.add("due this month", "forecast", -forecast["current_month_net_cents"])
    figures.check()
