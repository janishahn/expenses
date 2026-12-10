import json
from pathlib import Path

from expenses.cli.export_ios_fixtures import export_ios_fixtures
from expenses.cli.export_openapi import export_openapi


def test_export_openapi_writes_mobile_contract_schema(tmp_path) -> None:
    output_path = tmp_path / "openapi.json"

    written_path = export_openapi(output_path)

    assert written_path == output_path
    payload = json.loads(output_path.read_text())
    assert payload["info"]["title"] == "Expense Tracker"
    assert "/api/mobile/status" in payload["paths"]
    assert "/api/mobile/auth/login" in payload["paths"]
    assert "/api/dashboard" in payload["paths"]
    assert "/api/transactions" in payload["paths"]
    assert "MobileAuthIdentityOut" in payload["components"]["schemas"]
    assert "DashboardResponseOut" in payload["components"]["schemas"]
    assert "DashboardCategoryBudgetSummaryOut" in payload["components"]["schemas"]
    assert "TransactionsResponseOut" in payload["components"]["schemas"]
    assert "TransactionDetailOut" in payload["components"]["schemas"]
    report_options = payload["components"]["schemas"]["ReportOptions"]["properties"]
    assert "tag_ids" in report_options
    assert "excluded_tag_ids" in report_options


def test_checked_in_openapi_contract_is_fresh(tmp_path) -> None:
    output_path = tmp_path / "openapi.json"
    export_openapi(output_path)
    checked_in_path = (
        Path(__file__).resolve().parents[1]
        / "ios"
        / "ExpensesApp"
        / "Contract"
        / "openapi.json"
    )

    assert json.loads(output_path.read_text()) == json.loads(
        checked_in_path.read_text()
    )


def test_every_json_response_declares_its_fields() -> None:
    from expenses.app import app

    # An empty schema or a bare dict gives iOS and the web types nothing to check.
    untyped = [
        f"{method.upper()} {path} {status}"
        for path, operations in app.openapi()["paths"].items()
        for method, operation in operations.items()
        for status, response in operation["responses"].items()
        if status.startswith("2")
        and "application/json" in response.get("content", {})
        and (
            not (schema := response["content"]["application/json"].get("schema"))
            or (schema.get("type") == "object" and "properties" not in schema)
        )
    ]

    assert untyped == []


def test_export_ios_fixtures_writes_curated_foundation_snapshots(tmp_path) -> None:
    output_dir = tmp_path / "fixtures"

    written_dir = export_ios_fixtures(output_dir)

    assert written_dir == output_dir
    status = json.loads((output_dir / "mobile_status.json").read_text())
    identity = json.loads((output_dir / "mobile_auth_identity.json").read_text())
    api_error = json.loads((output_dir / "api_error.json").read_text())
    dashboard = json.loads((output_dir / "dashboard.json").read_text())
    transactions = json.loads((output_dir / "transactions.json").read_text())

    assert status["app"] == "expenses"
    assert status["timezone"] == "Europe/Berlin"
    assert identity["authenticated"] is True
    assert identity["session"]["device_name"] == "iPhone Simulator"
    assert api_error["request_id"] == "fixture-request-id"
    assert dashboard["kpis"]["balance"] == 235450
    assert dashboard["category_budget_summary"]["total"] == 1
    assert transactions["items"][0]["title"] == "Weekly groceries"
    assert "search" not in transactions
