import argparse
import json
import os
import random
import re
import runpy
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUTPUT_DIR = ROOT / "ios" / "ExpensesApp" / "Fixtures"
IOS_API_DIR = ROOT / "ios" / "ExpensesApp" / "ExpensesApp" / "API"

NO_FIXTURE = {
    "/api/admin/download-db": "a SQLite file",
    "/api/admin/export-csv": "a CSV file",
    "/api/assistant/chats/{}/stop": "no body",
    "/api/assistant/images/{}": "a JPEG",
    "/api/attachments/{}": "no body",
    "/api/attachments/{}/download": "a receipt file",
    "/api/attachments/{}/thumbnail": "an image",
    "/api/budgets/overrides": "no body",
    "/api/budgets/overrides/{}": "no body",
    "/api/budgets/templates": "no body",
    "/api/budgets/templates/apply-from": "no body",
    "/api/budgets/templates/{}": "no body",
    "/api/categories/{}": "no body",
    "/api/categories/{}/archive": "no body",
    "/api/categories/{}/restore": "no body",
    "/api/export/csv": "a CSV file",
    "/api/export/portable.zip": "a ZIP file",
    "/api/ingest": "a log filter value, not a request",
    "/api/mobile/auth/logout": "no body",
    "/api/mobile/auth/sessions/{}": "no body",
    "/api/portfolio/cfd-fees/{}": "no body",
    "/api/portfolio/imports/template.csv": "a CSV file",
    "/api/portfolio/imports/undo": "no body",
    "/api/portfolio/instruments/{}/logo": "an image",
    "/api/portfolio/instruments/{}/manual-prices/{}": "no body",
    "/api/portfolio/snapshots/{}": "no body",
    "/api/portfolio/year-summary.csv": "a CSV file",
    "/api/reconciliation/bank-rows/ignore-open": "no body",
    "/api/reimbursements/allocations/{}": "no body",
    "/api/reports/pdf": "a PDF file",
    "/api/tags/{}/archive": "no body",
    "/api/tags/{}/restore": "no body",
    "/api/templates/reorder": "no body",
    "/api/templates/{}": "no body",
    "/api/transactions/export.csv": "a CSV file",
    "/api/transactions/{}/category-suggestion/dismiss": "no body",
    "/api/transactions/{}/durable": "no body",
}

STUB_AI_FEATURE = {
    "enabled": True,
    "backend": "local",
    "model": "e2e-large",
    "thinking": "auto",
}


def amount_inputs() -> list[dict[str, Any]]:
    from expenses.services.csv_utils import parse_amount

    rng = random.Random(1)
    texts = ["1.234,56", "12,34", "12.34,56", "12,345"]
    for _ in range(2000):
        whole, fraction = divmod(rng.randrange(10 ** rng.randrange(1, 9)), 100)
        text = rng.choice(
            [
                f"{whole}.{fraction:02d}",
                f"{whole},{fraction:02d}",
                f"{whole:,}.{fraction:02d}",
                f"{whole:,}".replace(",", ".") + f",{fraction:02d}",
            ]
        )
        for _ in range(rng.randrange(3)):
            at = rng.randrange(len(text) + 1)
            text = (
                text[:at]
                + rng.choice("0123456789.,  €")
                + text[at + rng.randrange(2) :]
            )
        texts.append(rng.choice(["", "", "-"]) + text)
    rows = []
    for text in dict.fromkeys(texts):
        try:
            cents = parse_amount(text, allow_negative=True)
        except ValueError:
            cents = None
        rows.append({"text": text, "cents": cents})
    return rows


def ios_api_paths() -> set[str]:
    paths = set()
    for source in IOS_API_DIR.glob("*.swift"):
        for literal in re.findall(r'"(/api/[^"]*)"', source.read_text()):
            path = re.sub(r"\\\((?:[^()]|\([^()]*\))*\)", "{}", literal).split("?")[0]
            paths.add(path)
    return paths


def _template(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path)


class Capture:
    def __init__(self, client: Any, output_dir: Path) -> None:
        self.client = client
        self.output_dir = output_dir
        self.headers: dict[str, str] = {}
        self.covered: set[str] = set()

    def call(
        self,
        method: str,
        path: str,
        fixture: str | None = None,
        *,
        status: int | None = None,
        **kwargs: Any,
    ) -> Any:
        path_args = kwargs.pop("path_args", {})
        response = self.client.request(
            method, path.format(**path_args), headers=self.headers, **kwargs
        )
        if response.status_code != status if status else not response.is_success:
            raise RuntimeError(
                f"{method} {path} answered {response.status_code}: "
                f"{response.text[:800]}"
            )
        if response.status_code == 204 or not response.content:
            return None
        body = (
            [json.loads(line) for line in response.text.splitlines() if line.strip()]
            if response.headers.get("content-type", "").startswith(
                "application/x-ndjson"
            )
            else response.json()
        )
        if fixture is not None:
            target = self.output_dir / f"{fixture}.json"
            if target.exists():
                raise RuntimeError(f"fixture {fixture} written twice")
            target.write_text(
                json.dumps(body, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            self.covered.add(_template(path))
        return body

    def get(self, path: str, fixture: str | None = None, **kwargs: Any) -> Any:
        return self.call("GET", path, fixture, **kwargs)

    def post(self, path: str, fixture: str | None = None, **kwargs: Any) -> Any:
        return self.call("POST", path, fixture, **kwargs)

    def put(self, path: str, fixture: str | None = None, **kwargs: Any) -> Any:
        return self.call("PUT", path, fixture, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Any:
        return self.call("DELETE", path, **kwargs)


def _legacy_sqlite(path: Path) -> bytes:
    con = sqlite3.connect(path)
    try:
        con.executescript(
            """
            create table categories (id integer primary key, name text not null, type text not null);
            create table transactions (id integer primary key, amount text not null, category text not null, description text not null, transaction_date text not null, transaction_type text not null);
            create table recurring_transactions (id integer primary key, amount text not null, category text not null, description text not null, start_date text not null, recurrence_type text not null, interval integer not null, transaction_type text not null, last_processed_date text);
            insert into transactions (amount, category, description, transaction_date, transaction_type)
                values ('42.50', 'Legacy Food', 'Legacy lunch', '2025-01-03 08:15:00', 'expense');
            insert into recurring_transactions (amount, category, description, start_date, recurrence_type, interval, transaction_type, last_processed_date)
                values ('9.99', 'Legacy Food', 'Legacy subscription', '2025-01-01', 'monthly', 1, 'expense', '2025-02-01');
            """
        )
        con.commit()
    finally:
        con.close()
    return path.read_bytes()


def _capture_all(c: Capture, scratch: Path) -> None:
    from expenses.core.clock import local_today

    today = local_today()
    month = today.strftime("%Y-%m")
    device = {"device_id": "fixture-device", "device_name": "iPhone Simulator"}

    c.post(
        "/api/mobile/auth/setup",
        "api_error_setup_done",
        status=409,
        json={"username": "x", "password": "password-1", **device},
    )
    c.get("/api/mobile/auth/me", "api_error_unauthorized", status=401)
    c.post(
        "/api/mobile/auth/signup",
        "mobile_signup",
        json={"username": "member", "password": "member-pass-1", **device},
    )
    identity = c.post(
        "/api/mobile/auth/login",
        "mobile_login",
        json={"username": "test", "password": "test", **device},
    )
    c.headers["Authorization"] = f"Bearer {identity['token']}"
    c.get("/api/mobile/auth/me", "mobile_me")
    c.post(
        "/api/mobile/auth/admin-elevation",
        "mobile_admin_elevation",
        json={"password": "test"},
    )
    c.post(
        "/api/transactions",
        "api_error_validation",
        status=422,
        json={"title": ""},
    )
    c.get("/api/mobile/auth/sessions", "mobile_sessions")

    c.put(
        "/api/admin/ai/settings",
        "save_admin_ai_settings",
        json={
            "features": dict.fromkeys(
                (
                    "spending_chat",
                    "chat_titles",
                    "transaction_triage",
                    "rule_mining",
                    "receipt_items",
                ),
                STUB_AI_FEATURE,
            )
        },
    )
    c.get("/api/admin/ai/settings", "admin_ai_settings")
    c.get("/api/mobile/status", "mobile_status")
    c.get("/api/admin/ai/models", "admin_ai_models", params={"backend": "local"})

    c.get("/api/settings", "settings")
    c.post(
        "/api/transactions",
        json={
            "date": str(today),
            "occurred_at": f"{today}T10:00:00",
            "type": "expense",
            "amount_cents": 1250,
            "title": "Fixture kiosk",
        },
    )
    c.put(
        "/api/settings/auto-categorization",
        "save_auto_categorization",
        json={"enabled": True, "threshold": 0.8},
    )
    c.post("/api/settings/ingest-token", "create_ingest_token")
    anchor = c.post(
        "/api/settings/balance-anchors",
        "save_balance_anchor",
        json={"as_of_at": f"{today}T08:00:00", "balance_cents": 123456},
    )
    c.put(
        "/api/settings/balance-anchors/{id}",
        "update_balance_anchor",
        path_args={"id": anchor["id"]},
        json={"as_of_at": f"{today}T09:00:00", "balance_cents": 123400},
    )
    c.delete("/api/settings/balance-anchors/{id}", path_args={"id": anchor["id"]})

    period = {"period": "this_month"}
    c.get("/api/dashboard", "dashboard", params=period)
    c.get("/api/dashboard/balance-history", "balance_history", params={"months": 12})
    c.get(
        "/api/category-breakdown",
        "category_spending_bands",
        params={**period, "view": "monthly", "months": 6},
    )
    transactions = c.get(
        "/api/transactions",
        "transactions",
        params={"period": "all", "page": 1, "limit": 50},
    )
    c.get(
        "/api/transactions/uncategorized",
        "uncategorized_transactions",
        params={"period": "all", "page": 1, "limit": 50},
    )
    items = transactions["items"]
    reimbursement = next(item for item in items if item["is_reimbursement"])
    with_attachment = next(item for item in items if item["has_attachments"])
    expense = next(
        item
        for item in items
        if item["type"] == "expense" and item["reimbursed_total_cents"] > 0
    )
    detail = c.get(
        "/api/transactions/{id}", "transaction_detail", path_args={"id": expense["id"]}
    )
    c.get(
        "/api/transactions/{id}",
        "transaction_detail_with_attachment",
        path_args={"id": with_attachment["id"]},
    )
    c.get(
        "/api/transactions/{id}/reimbursements",
        "transaction_reimbursements",
        path_args={"id": expense["id"]},
    )
    c.get(
        "/api/reimbursements/{id}/expense-search",
        "search_reimbursement_expenses",
        path_args={"id": reimbursement["id"]},
        params={"q": "", "limit": 20},
    )

    c.get("/api/categories", "categories", params=period)
    options = c.get("/api/categories/options", "category_options")
    tags = c.get("/api/tags", "tags", params=period)
    c.get("/api/tags/options", "tag_options", params={"include_archived": 1})
    c.get(
        "/api/tags/{id}",
        "tag_detail",
        path_args={"id": tags["tags"][0]["id"]},
        params=period,
    )
    c.get("/api/templates", "templates")
    c.get("/api/rules", "rules")
    expense_category = next(
        item for item in options["categories"] if item["type"] == "expense"
    )
    rule_body = {
        "name": "Fixture rule",
        "match_type": "contains",
        "match_value": "fixture",
        "set_category_id": expense_category["id"],
    }
    c.post(
        "/api/rules/preview",
        "preview_rule",
        json={**rule_body, "match_value": expense["title"]},
    )
    rule = c.post("/api/rules", "create_rule", json=rule_body)
    c.put(
        "/api/rules/{id}",
        "update_rule",
        path_args={"id": rule["id"]},
        json={**rule_body, "name": "Fixture rule 2"},
    )
    c.delete("/api/rules/{id}", path_args={"id": rule["id"]})
    c.post("/api/ai/rules/mine", "mine_rule_suggestions")
    suggestions = c.get("/api/ai/rules/suggestions", "rule_suggestions")
    c.post(
        "/api/ai/rules/suggestions/{id}/accept",
        "accept_rule_suggestion",
        path_args={"id": suggestions[0]["id"]},
    )
    c.post(
        "/api/ai/rules/suggestions/{id}/reject",
        "reject_rule_suggestion",
        path_args={"id": suggestions[1]["id"]},
    )

    c.post(
        "/api/budgets/templates",
        json={
            "frequency": "yearly",
            "category_id": expense_category["id"],
            "amount_cents": 120000,
            "starts_on": str(today.replace(month=1, day=1)),
        },
    )
    c.get(
        "/api/budgets",
        "budgets",
        params={"view": "workspace", "month": month, "year": today.year},
    )
    c.get("/api/budgets/burndown", "budget_burndown", params={"month": month})
    c.get("/api/digest", "digest")
    c.get("/api/forecast", "forecast", params={"horizon": 6, "mode": "full"})
    recurring = c.get("/api/recurring", "recurring")
    rule_id = recurring["rules"][0]["id"]
    c.post(
        "/api/forecast/scenario",
        "forecast_scenario",
        params={"mode": "full"},
        json={
            "horizon": 6,
            "modifications": [
                {
                    "type": "modify_rule",
                    "rule_id": rule_id,
                    "new_amount_cents": 1000,
                    "effective_month": month,
                }
            ],
        },
    )
    insights = {"period": "last_12_months", "spread_durables": "false"}
    c.get("/api/insights", "insights", params=insights)
    c.get(
        "/api/insights/month-grid",
        "insights_month_grid",
        params={"kind": "expense", "spread_durables": "false"},
    )
    c.get(
        "/api/insights/recurring-split",
        "insights_recurring_split",
        params={"spread_durables": "false"},
    )
    c.get(
        "/api/insights/day-calendar",
        "insights_day_calendar",
        params={"spread_durables": "false"},
    )
    c.get("/api/insights/budget-history", "insights_budget_history")

    c.get(
        "/api/recurring/{id}/occurrences",
        "recurring_occurrences",
        path_args={"id": rule_id},
    )
    c.post(
        "/api/recurring/preview",
        "preview_recurring",
        json={"start_date": str(today), "interval_unit": "month", "interval_count": 1},
    )
    recurring_body = {
        "name": "Fixture subscription",
        "type": "expense",
        "currency_code": "EUR",
        "amount_cents": 999,
        "category_id": expense_category["id"],
        "anchor_date": str(today + timedelta(days=3)),
        "interval_unit": "month",
        "interval_count": 1,
        "next_occurrence": str(today + timedelta(days=3)),
        "auto_post": False,
    }
    created_rule = c.post(
        "/api/recurring", "create_recurring_rule", json=recurring_body
    )
    c.put(
        "/api/recurring/{id}",
        "update_recurring_rule",
        path_args={"id": created_rule["id"]},
        json={**recurring_body, "amount_cents": 1099},
    )
    c.delete("/api/recurring/{id}", path_args={"id": created_rule["id"]})

    merge_categories = [
        c.post("/api/categories", json={"name": name, "type": "expense"})
        for name in ("Fixture source", "Fixture target")
    ]
    category_merge = {
        "source_category_id": merge_categories[0]["id"],
        "target_category_id": merge_categories[1]["id"],
    }
    c.put(
        "/api/categories/{id}",
        path_args={"id": merge_categories[0]["id"]},
        json={"name": "Fixture source"},
    )
    c.post(
        "/api/categories/merge/preview",
        "preview_category_merge",
        json=category_merge,
    )
    c.post("/api/categories/merge", "merge_categories", json=category_merge)

    fixture_tags = [
        c.post("/api/tags", json={"name": name})
        for name in ("Fixture tag a", "Fixture tag b")
    ]
    tag_merge = {
        "source_tag_id": fixture_tags[0]["id"],
        "target_tag_id": fixture_tags[1]["id"],
    }
    c.put(
        "/api/tags/{id}",
        path_args={"id": fixture_tags[0]["id"]},
        json={"name": "Fixture tag a"},
    )
    c.post("/api/tags/merge/preview", "preview_tag_merge", json=tag_merge)
    c.post("/api/tags/merge", "merge_tags", json=tag_merge)
    c.delete("/api/tags/{id}", path_args={"id": fixture_tags[1]["id"]})
    c.post(
        "/api/templates",
        json={
            "name": "Fixture template",
            "type": "expense",
            "category_id": expense_category["id"],
        },
    )

    created = c.post(
        "/api/transactions",
        "create_transaction",
        json={
            "date": str(today),
            "occurred_at": f"{today}T12:00:00",
            "type": "expense",
            "amount_cents": 1299,
            "title": "Fixture lunch",
            "category_id": expense_category["id"],
        },
    )
    created_detail = c.get("/api/transactions/{id}", path_args={"id": created["id"]})
    c.put(
        "/api/transactions/{id}",
        "update_transaction",
        path_args={"id": created["id"]},
        json={
            "date": str(today),
            "occurred_at": f"{today}T12:00:00",
            "type": "expense",
            "amount_cents": 1399,
            "title": "Fixture lunch",
            "category_id": expense_category["id"],
            "expected_updated_at": created_detail["updated_at"],
        },
    )
    receipt = c.post(
        "/api/transactions/{id}/attachments",
        "upload_attachment",
        path_args={"id": created["id"]},
        files={"file": ("receipt.png", _png(), "image/png")},
    )
    c.post(
        "/api/attachments/{id}/items/read",
        "read_receipt_items",
        path_args={"id": receipt["id"]},
    )
    seeded_receipt = next(
        attachment
        for attachment in c.get(
            "/api/transactions/{id}", path_args={"id": with_attachment["id"]}
        )["attachments"]
        if attachment["items"]
    )
    c.put(
        "/api/attachments/{id}/items/{item}",
        "rename_receipt_item",
        path_args={
            "id": seeded_receipt["id"],
            "item": seeded_receipt["items"][0]["id"],
        },
        json={"product": "Fixture product"},
    )
    refund = c.post(
        "/api/transactions",
        json={
            "date": str(today),
            "occurred_at": f"{today}T13:00:00",
            "type": "income",
            "amount_cents": 500,
            "title": "Fixture refund",
            "is_reimbursement": True,
        },
    )
    allocation = c.post(
        "/api/reimbursements/{id}/allocations",
        "save_reimbursement_allocation",
        path_args={"id": refund["id"]},
        json={"expense_transaction_id": created["id"], "amount_cents": 1},
    )
    c.delete(
        "/api/reimbursements/allocations/{id}",
        path_args={"id": allocation["allocation_id"]},
    )
    c.get(
        "/api/transactions/{id}/open-reimbursements",
        "open_reimbursements",
        path_args={"id": created["id"]},
    )

    bulk_selection = {"mode": "ids", "transaction_ids": [created["id"]]}
    bulk_operation = {"set_category_id": detail["category"]["id"]}
    c.post(
        "/api/transactions/bulk/preview",
        "preview_bulk_edit",
        json={"selection": bulk_selection, "operation": bulk_operation},
    )
    c.post(
        "/api/transactions/bulk/apply",
        "apply_bulk_edit",
        json={"selection": bulk_selection, "operation": bulk_operation},
    )
    c.delete("/api/transactions/{id}", path_args={"id": created["id"]})
    c.get("/api/transactions/deleted", "deleted_transactions", params={"page": 1})
    c.post(
        "/api/transactions/deleted/restore",
        "restore_deleted_transactions",
        json={"ids": [created["id"]]},
    )
    c.delete("/api/transactions/{id}", path_args={"id": created["id"]})
    c.post(
        "/api/transactions/deleted/purge",
        "purge_deleted_transactions",
        json={"ids": [created["id"]]},
    )

    csv_import = (
        "Date,Type,IsReimbursement,Amount,Category,Title\n"
        f"{today},expense,0,10.00,{expense_category['name']},Imported row\n"
    )
    for step, fixture in (("preview", "preview_csv"), ("commit", "commit_csv")):
        c.post(
            f"/api/import/csv/{step}",
            fixture,
            files={"file": ("import.csv", csv_import, "text/csv")},
        )

    c.get("/api/reconciliation/accounts", "bank_accounts")
    rows = c.get(
        "/api/reconciliation/bank-rows",
        "bank_rows",
        params={"view": "open", "page": 1, "limit": 50},
    )
    c.get(
        "/api/reconciliation/bank-rows",
        "bank_rows_resolved",
        params={"view": "resolved", "page": 1, "limit": 50},
    )
    open_rows = rows["items"]
    c.get(
        "/api/reconciliation/bank-rows/{id}/candidates",
        "bank_row_candidates",
        path_args={"id": open_rows[0]["id"]},
        params={"query": "", "limit": 8},
    )
    bank_csv = (
        "Buchungstag;Wertstellung;Buchungstext;Auftraggeber / Begünstigter;"
        "Betrag;Währung;Verwendungszweck\n"
        f"{today:%d.%m.%Y};{today:%d.%m.%Y};Kartenzahlung;Fixture Markt;-12,34;EUR;"
        "Fixture purchase\n"
        f"{today:%d.%m.%Y};{today:%d.%m.%Y};Lastschrift;Fixture Strom;-56,78;EUR;"
        "Fixture bill\n"
    ).encode("cp1252")
    for step, fixture in (
        ("preview", "preview_commerzbank_csv"),
        ("commit", "commit_commerzbank_csv"),
    ):
        c.post(
            f"/api/reconciliation/commerzbank-csv/{step}",
            fixture,
            data={"account_label": "Fixture Giro"},
            files={"file": ("commerzbank.csv", bank_csv, "text/csv")},
        )
    fixture_rows = c.get(
        "/api/reconciliation/bank-rows",
        params={"view": "open", "page": 1, "limit": 50, "account": "Fixture Giro"},
    )["items"]
    suggested = [row for row in open_rows if row["suggested_transaction"]]
    c.post(
        "/api/reconciliation/bank-rows/{id}/accept-suggestion",
        "accept_bank_row_suggestion",
        path_args={"id": suggested[0]["id"]},
    )
    c.post(
        "/api/reconciliation/bank-rows/{id}/reopen",
        path_args={"id": suggested[0]["id"]},
        json={},
    )
    c.post(
        "/api/reconciliation/bank-rows/accept-suggestions",
        "accept_bank_row_suggestions",
        json={"row_ids": [suggested[0]["id"]]},
    )
    c.post(
        "/api/reconciliation/bank-rows/{id}/ignore",
        "ignore_bank_row",
        path_args={"id": fixture_rows[0]["id"]},
        json={"reason": "Fixture"},
    )
    c.post(
        "/api/reconciliation/bank-rows/{id}/reopen",
        "reopen_bank_row",
        path_args={"id": fixture_rows[0]["id"]},
        json={},
    )
    c.post(
        "/api/reconciliation/bank-rows/{id}/match-transaction",
        "match_bank_row",
        path_args={"id": fixture_rows[0]["id"]},
        json={"transaction_id": expense["id"]},
    )
    c.post(
        "/api/transactions/{id}/durable",
        path_args={"id": expense["id"]},
        json={"expected_lifespan_days": 730},
    )
    c.get(
        "/api/transactions/{id}",
        "transaction_detail_with_bank_row",
        path_args={"id": expense["id"]},
    )
    c.post(
        "/api/reconciliation/bank-rows/{id}/create-transaction",
        "create_transaction_from_bank_row",
        path_args={"id": fixture_rows[1]["id"]},
        json={"date": str(today), "title": "Fixture bill"},
    )

    _capture_assistant(c)
    _capture_admin(c, scratch)
    _capture_portfolio(c, today)


def _capture_assistant(c: Capture) -> None:
    c.get("/api/assistant/settings", "assistant_settings")
    c.put("/api/assistant/settings", "save_assistant_settings", json={"chat_days": 14})
    c.get("/api/assistant/capabilities", "assistant_capabilities")
    events = c.post(
        "/api/assistant/messages/stream",
        "assistant_message_stream",
        data={"message": "What did I spend most on?"},
    )
    chat_id = events[0]["chat_id"]
    c.post(
        "/api/assistant/chats/{id}/retry/stream",
        "assistant_retry_stream",
        path_args={"id": chat_id},
    )
    slow_turn_errors: list[RuntimeError] = []

    def run_slow_turn() -> None:
        try:
            c.post(
                "/api/assistant/messages/stream",
                data={"chat_id": chat_id, "message": "Answer slow"},
            )
        except RuntimeError as error:
            slow_turn_errors.append(error)

    slow_turn = threading.Thread(target=run_slow_turn)
    slow_turn.start()
    deadline = time.monotonic() + 30
    while not c.get("/api/assistant/chats/{id}", path_args={"id": chat_id})["running"]:
        if slow_turn_errors or not slow_turn.is_alive():
            raise RuntimeError("the slow Assistant turn ended before it ran") from (
                slow_turn_errors[0] if slow_turn_errors else None
            )
        if time.monotonic() > deadline:
            raise RuntimeError("the slow Assistant turn never started running")
        time.sleep(0.05)
    stop = threading.Timer(
        1.0,
        c.post,
        args=("/api/assistant/chats/{id}/stop",),
        kwargs={"path_args": {"id": chat_id}},
    )
    stop.start()
    c.get(
        "/api/assistant/chats/{id}/stream",
        "assistant_follow_stream",
        path_args={"id": chat_id},
    )
    stop.join()
    slow_turn.join()
    proposal = c.post(
        "/api/assistant/messages/stream",
        "assistant_proposal_stream",
        data={"chat_id": chat_id, "message": "add lunch"},
    )
    card = next(
        event["item"]
        for event in reversed(proposal)
        if event.get("item", {}).get("kind") == "approval"
    )
    c.post(
        "/api/assistant/chats/{id}/approvals/stream",
        "assistant_decision_stream",
        path_args={"id": chat_id},
        json={"item_id": card["id"], "approve": True},
    )
    c.get("/api/assistant/chats", "assistant_chats")
    c.get("/api/assistant/chats/{id}", "assistant_chat", path_args={"id": chat_id})
    c.get(
        "/api/admin/ai/usage/chats/{id}",
        "ai_usage_chat",
        path_args={"id": chat_id},
    )
    c.get(
        "/api/admin/ai/usage",
        "ai_usage",
        params={"period": "month", "chats": 10},
    )


def _capture_admin(c: Capture, scratch: Path) -> None:
    c.get("/api/admin/info", "admin_info")
    c.get("/api/admin/system-health", "admin_system_health")
    c.get("/api/admin/logs", "admin_logs", params={"limit": 40})
    c.get(
        "/api/admin/purge-deleted/preview", "purge_deleted_preview", params={"days": 30}
    )
    c.post("/api/admin/purge-deleted", "purge_deleted", json={"days": 30})
    c.post("/api/admin/rebuild-rollups", "rebuild_rollups")
    c.post("/api/admin/recurring-catch-up", "recurring_catch_up")
    preview = c.post(
        "/api/import/sqlite/preview",
        "preview_legacy_sqlite",
        files={
            "file": (
                "legacy.db",
                _legacy_sqlite(scratch / "legacy.db"),
                "application/octet-stream",
            )
        },
    )
    c.post(
        "/api/import/sqlite/commit",
        "commit_legacy_sqlite",
        json={
            "token": preview["token"],
            "mapping_targets": [
                {
                    "legacy_type": "expense",
                    "legacy_category": "Legacy Food",
                    "target": "create",
                }
            ],
            "options": {
                "import_recurring_rules": False,
                "recurring_auto_post": False,
                "link_recurring_transactions": False,
                "preserve_time_in_title": False,
            },
        },
    )


def _capture_portfolio(c: Capture, today: date) -> None:
    c.get("/api/portfolio/preferences", "portfolio_preferences")
    c.put(
        "/api/portfolio/preferences",
        "save_portfolio_preferences",
        json={"expenses_enabled": True, "portfolio_enabled": True},
    )
    c.get("/api/portfolio/refresh-status", "portfolio_refresh_status")
    accounts = c.get("/api/portfolio/accounts", "portfolio_accounts")["accounts"]
    depot = next(item for item in accounts if item["kind"] == "real")
    paper = next(item for item in accounts if item["kind"] == "paper")
    account = c.post(
        "/api/portfolio/accounts",
        "portfolio_account",
        json={"name": "Fixture depot", "kind": "real"},
    )
    c.put(
        "/api/portfolio/accounts/{id}",
        "update_portfolio_account",
        path_args={"id": account["id"]},
        json={"name": "Fixture depot 2", "kind": "real"},
    )
    for step in ("archive", "restore"):
        c.post(
            f"/api/portfolio/accounts/{{id}}/{step}",
            f"{step}_portfolio_account",
            path_args={"id": account["id"]},
        )
    with_snapshots = next(
        (
            item
            for item in accounts
            if c.get(
                "/api/portfolio/accounts/{id}/snapshots", path_args={"id": item["id"]}
            )["snapshots"]
        ),
        None,
    )
    if with_snapshots is None:
        raise RuntimeError("the seed has no snapshots")
    c.get(
        "/api/portfolio/accounts/{id}/snapshots",
        "portfolio_snapshots",
        path_args={"id": with_snapshots["id"]},
    )
    portfolio_transactions = c.get(
        "/api/portfolio/transactions",
        "portfolio_transactions",
        params={"account_id": depot["id"]},
    )["transactions"]
    c.get(
        "/api/portfolio/derived-entries",
        "portfolio_derived_entries",
        params={"depot_id": depot["id"]},
    )
    buy = next(item for item in portfolio_transactions if item["kind"] == "buy")
    booking = {
        "account_id": account["id"],
        "kind": "buy",
        "occurred_on": str(today - timedelta(days=7)),
        "isin": buy["instrument"]["isin"],
        "quantity_e8": 100_000_000,
        "price_micros": 50_000_000,
        "gross_cents": 5000,
        "fee_cents": 100,
        "net_cents": -5100,
    }
    created = c.post(
        "/api/portfolio/transactions", "portfolio_transaction", json=booking
    )
    c.put(
        "/api/portfolio/transactions/{id}",
        "update_portfolio_transaction",
        path_args={"id": created["id"]},
        json={**booking, "fee_cents": 0, "net_cents": -5000},
    )
    c.delete("/api/portfolio/transactions/{id}", path_args={"id": created["id"]})
    c.delete("/api/portfolio/accounts/{id}", path_args={"id": account["id"]})

    c.get(
        "/api/portfolio/accounts/{id}/cfds",
        "portfolio_cfds",
        path_args={"id": paper["id"]},
    )
    c.get(
        "/api/portfolio/cfd-underlyings/lookup",
        "lookup_cfd_underlying",
        params={"symbol": "MERWE.DE"},
    )
    cfd_body = {
        "account_id": paper["id"],
        "symbol": "MERWE.DE",
        "direction": "long",
        "units_e8": 100_000_000,
        "open_price_micros": 10_000_000,
        "opened_on": str(today - timedelta(days=14)),
        "margin_cents": 500,
        "margin_currency": "EUR",
    }
    cfd = c.post("/api/portfolio/cfds", "portfolio_cfd", json=cfd_body)
    c.put(
        "/api/portfolio/cfds/{id}",
        "update_portfolio_cfd",
        path_args={"id": cfd["id"]},
        json={**cfd_body, "units_e8": 200_000_000},
    )
    fee = c.post(
        "/api/portfolio/cfd-fees",
        "portfolio_cfd_fee",
        json={
            "account_id": paper["id"],
            "symbol": "MERWE.DE",
            "charged_on": str(today - timedelta(days=7)),
            "amount_cents": 12,
        },
    )
    del fee
    c.delete("/api/portfolio/cfds/{id}", path_args={"id": cfd["id"]})

    instrument = c.post(
        "/api/portfolio/instruments",
        "portfolio_instrument",
        json={"isin": buy["instrument"]["isin"]},
    )
    instrument_id = instrument["id"]
    c.get(
        "/api/portfolio/instruments/{id}/prices",
        "portfolio_price_history",
        path_args={"id": instrument_id},
    )
    c.get(
        "/api/portfolio/instruments/{id}/intraday",
        "portfolio_instrument_intraday",
        path_args={"id": instrument_id},
        params={"range": "1d"},
    )
    c.put(
        "/api/portfolio/instruments/{id}/manual-prices",
        "portfolio_manual_price",
        path_args={"id": instrument_id},
        json={"price_date": str(today - timedelta(days=1)), "price_micros": 12_340_000},
    )
    c.get(
        "/api/portfolio/instruments/{id}/manual-prices",
        "portfolio_manual_prices",
        path_args={"id": instrument_id},
    )
    c.get(
        "/api/portfolio/price-on",
        "portfolio_price_on",
        params={
            "isin": buy["instrument"]["isin"],
            "on": str(today - timedelta(days=3)),
        },
    )
    c.get(
        "/api/portfolio/instruments/{id}/settings",
        "portfolio_instrument_settings",
        path_args={"id": instrument_id},
    )
    c.call(
        "PATCH",
        "/api/portfolio/instruments/{id}/settings",
        "update_portfolio_instrument_settings",
        path_args={"id": instrument_id},
        json={"note": "Fixture note", "tag": "Fixture"},
    )
    c.get("/api/portfolio/instrument-settings", "portfolio_all_instrument_settings")
    c.get("/api/portfolio/holdings", "portfolio_holdings")
    c.get("/api/portfolio/performance", "portfolio_performance")
    c.get("/api/portfolio/returns", "portfolio_returns")
    c.get("/api/portfolio/intraday", "portfolio_intraday", params={"range": "1d"})
    c.get("/api/portfolio/realized-gains", "portfolio_realized_gains")
    c.get("/api/portfolio/dividends", "portfolio_dividends")
    c.get("/api/portfolio/dividend-income", "portfolio_dividend_income")
    c.get("/api/portfolio/fees-and-taxes", "portfolio_fees_and_taxes")
    c.get("/api/portfolio/net-worth", "portfolio_net_worth")
    c.get("/api/portfolio/year-summary", "portfolio_year_summary")
    targets = c.get("/api/portfolio/tag-targets", "portfolio_tag_targets")["targets"]
    c.put(
        "/api/portfolio/tag-targets",
        "replace_portfolio_tag_targets",
        json={"targets": targets},
    )
    c.get(
        "/api/portfolio/allocation/tags",
        "portfolio_tag_allocation",
        params={"invest_cents": 100_000},
    )

    template = c.client.get(
        "/api/portfolio/imports/template.csv", headers=c.headers
    ).content
    files = {"files": ("holdings.csv", template, "text/csv")}
    preview = c.post(
        "/api/portfolio/imports/preview",
        "portfolio_import_preview",
        data={"new_depot_name": "Fixture import"},
        files=files,
    )
    del preview
    c.post(
        "/api/portfolio/imports/commit",
        "portfolio_import_result",
        data={"new_depot_name": "Fixture import"},
        files=files,
    )


def _store_rule_suggestions_mining_cannot_derive_from_the_seed() -> None:
    from sqlalchemy import select

    from expenses.db.models import Category, RuleLLMSuggestion
    from expenses.db.session import SessionLocal

    with SessionLocal() as session:
        category = session.scalars(
            select(Category).where(Category.user_id == 1, Category.type == "expense")
        ).first()
        session.add_all(
            RuleLLMSuggestion(
                user_id=1,
                name=f"{value} purchases",
                match_type="contains",
                match_value=value,
                transaction_type="expense",
                set_category_id=category.id if category else None,
                add_tags_json='["Fixture"]',
                confidence_bps=9000,
                reason="Recent corrections agree.",
                evidence_transaction_ids_json="[]",
            )
            for value in ("FIXTURE A", "FIXTURE B")
        )
        session.commit()


def _install_market_with_intraday(market: dict[str, Any]) -> None:
    import httpx

    from expenses.api import portfolio_cfd_routes, portfolio_routes
    from expenses.cli.mock_db import demo_close
    from expenses.core.clock import local_today
    from expenses.services import market_data

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/v8/finance/spark":
            return market["_handle"](request)
        now = int(time.time())
        series = {}
        for symbol in request.url.params["symbols"].split(","):
            security = market["_BY_SYMBOL"].get(symbol)
            if security is not None:
                close = float(demo_close(security, local_today()))
                series[symbol] = {
                    "timestamp": [now - 1800, now - 900],
                    "close": [close, round(close * 1.01, 4)],
                    "previousClose": close,
                }
        return httpx.Response(200, json=series)

    def client(*, pace_secs: float = 0.0, timeout: float = 10.0) -> httpx.Client:  # noqa: ARG001
        return httpx.Client(transport=httpx.MockTransport(answer))

    for module in (market_data, portfolio_routes, portfolio_cfd_routes):
        module.new_client = client  # ty: ignore[invalid-assignment]


def _png() -> bytes:
    from expenses.cli.mock_db import demo_logo_png

    return demo_logo_png()


def export_ios_fixtures(output_dir: Path = DEFAULT_OUTPUT_DIR) -> Path:
    output_dir = output_dir.resolve()
    if (
        output_dir != DEFAULT_OUTPUT_DIR
        and output_dir.exists()
        and any(output_dir.iterdir())
    ):
        raise RuntimeError(f"refusing to write into the non-empty {output_dir}")
    with tempfile.TemporaryDirectory(prefix="expenses-ios-fixtures-") as tmp:
        scratch = Path(tmp).resolve()
        data_dir = scratch / "data"
        os.environ.update(
            EXPENSES_DATA_DIR=str(data_dir),
            EXPENSES_DATABASE_URL=f"sqlite:///{data_dir / 'expenses.db'}",
            EXPENSES_RECEIPTS_DIR=str(data_dir / "receipts"),
            EXPENSES_SQLITE_IMPORT_DIR=str(data_dir / "imports"),
            EXPENSES_CSRF_SECRET_FILE=str(data_dir / "secrets" / "csrf_secret"),
            EXPENSES_LOG_DIR=str(scratch / "logs"),
            EXPENSES_ENV="test",
            EXPENSES_LOG_LEVEL_STDOUT="ERROR",
            EXPENSES_AUTH_PASSWORD_HASH_ITERATIONS="1000",
            EXPENSES_AUTH_SIGNUP_ENABLED="true",
            EXPENSES_AI_BACKENDS="local",
            EXPENSES_AI_LOCAL_KIND="openai-compatible",
        )
        runpy.run_path(str(ROOT / "tests" / "e2e_ai_provider.py"))["install"]()
        _install_market_with_intraday(
            runpy.run_path(str(ROOT / "tests" / "e2e_market_provider.py"))
        )

        from expenses.cli.mock_db import db_path_from_url, seed
        from expenses.core.config import get_settings

        settings = get_settings()
        for path in (
            db_path_from_url(settings.database_url),
            settings.data_dir,
            settings.receipts_dir,
            settings.sqlite_import_dir,
            settings.log_dir,
        ):
            if path is None or not path.resolve().is_relative_to(scratch):
                raise RuntimeError(f"refusing to export with {path} outside {scratch}")
        if seed(yes=True) != 0:
            raise RuntimeError("seeding failed")
        _store_rule_suggestions_mining_cannot_derive_from_the_seed()

        from fastapi.testclient import TestClient

        import expenses.app as app_main

        captured = scratch / "fixtures"
        captured.mkdir()
        app_main.scheduler_manager.start = lambda: None
        with TestClient(app_main.app) as client:
            capture = Capture(client, captured)
            _capture_all(capture, scratch)
        (captured / "amount_inputs.json").write_text(
            json.dumps(amount_inputs(), ensure_ascii=False) + "\n", encoding="utf-8"
        )

        ios_paths = ios_api_paths()
        missing = sorted(ios_paths - capture.covered - NO_FIXTURE.keys())
        if missing:
            raise RuntimeError(
                "iOS calls these paths, which have no fixture and no reason in "
                f"NO_FIXTURE: {missing}"
            )
        stale = sorted(NO_FIXTURE.keys() - ios_paths)
        if stale:
            raise RuntimeError(f"iOS no longer calls these NO_FIXTURE paths: {stale}")

        output_dir.mkdir(parents=True, exist_ok=True)
        if output_dir == DEFAULT_OUTPUT_DIR:
            for old in output_dir.glob("*.json"):
                old.unlink()
        for fixture in captured.glob("*.json"):
            shutil.move(fixture, output_dir / fixture.name)
    return output_dir


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Capture the JSON the iOS app decodes, from a seeded throwaway backend."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Output directory, default: {DEFAULT_OUTPUT_DIR.relative_to(ROOT)}",
    )
    args = parser.parse_args()
    output_dir = export_ios_fixtures(args.output_dir)
    count = len(list(output_dir.glob("*.json")))
    print(f"Wrote {count} iOS fixtures to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
