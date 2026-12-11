import json
import os
import subprocess
import sys
from pathlib import Path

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


def _export_ios_fixtures(output_dir: Path, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "expenses.cli.export_ios_fixtures"]
        + ["--output-dir", str(output_dir)],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )


def test_export_ios_fixtures_covers_every_ios_api_path_in_isolation(tmp_path) -> None:
    developer = tmp_path / "developer"
    kept = developer / "receipts" / "mock" / "receipt.jpg"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"real receipt")
    output_dir = tmp_path / "fixtures"

    result = _export_ios_fixtures(
        output_dir,
        EXPENSES_DATABASE_URL=f"sqlite:///{developer / 'expenses.db'}",
        EXPENSES_RECEIPTS_DIR=str(developer / "receipts"),
        EXPENSES_SQLITE_IMPORT_DIR=str(developer / "imports"),
        EXPENSES_CSRF_SECRET_FILE=str(developer / "csrf_secret"),
        EXPENSES_LOG_DIR=str(developer / "logs"),
    )

    assert result.returncode == 0, result.stderr[-4000:]
    assert len(list(output_dir.glob("*.json"))) > 100
    assert [path for path in developer.rglob("*") if path.is_file()] == [kept]


def test_export_ios_fixtures_refuses_a_non_empty_output_dir(tmp_path) -> None:
    output_dir = tmp_path / "fixtures"
    output_dir.mkdir()
    (output_dir / "keep.json").write_text("{}")

    result = _export_ios_fixtures(output_dir)

    assert result.returncode != 0
    assert "refusing to write into the non-empty" in result.stderr
    assert [path.name for path in output_dir.iterdir()] == ["keep.json"]
