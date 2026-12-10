import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from alembic.config import Config

from alembic import command
from expenses.core.config import get_settings


def test_auto_categorization_migration_preserves_ledger_and_starts_opted_out(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202610031200")
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            INSERT INTO users (id, username, password_hash, is_admin, created_at, updated_at)
            VALUES (1, 'test', 'unused', 0, '2026-10-01', '2026-10-01')
        """)
        conn.execute("""
            INSERT INTO categories (id, user_id, name, type, "order", created_at, updated_at)
            VALUES (1, 1, 'Bakery', 'expense', 0, '2026-10-01', '2026-10-01')
        """)
        conn.execute("""
            INSERT INTO transactions (id, user_id, date, occurred_at, type,
                is_reimbursement, amount_cents, category_id, title, created_at, updated_at)
            VALUES (1, 1, '2026-10-01', '2026-10-01 12:00:00', 'expense',
                0, 550, 1, 'Corner bakery', '2026-10-01', '2026-10-01')
        """)
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT category_id, amount_cents, auto_category_confidence FROM transactions"
        ).fetchone() == (1, 550, None)
        assert conn.execute(
            "SELECT COUNT(*) FROM auto_categorization_preferences"
        ).fetchone() == (0,)
        conn.execute("INSERT INTO auto_categorization_preferences (user_id) VALUES (1)")
        assert conn.execute(
            "SELECT enabled, threshold, training_status FROM auto_categorization_preferences"
        ).fetchone() == (0, 0.8, "untrained")
    command.downgrade(cfg, "202610031200")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT category_id, amount_cents FROM transactions"
        ).fetchone() == (1, 550)
    get_settings.cache_clear()


def test_tag_auto_attach_migration_preserves_tags_and_enforces_complete_periods(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202606281700")

    now = datetime(2026, 8, 14, 12, 0, 0).isoformat(sep=" ")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO tags (
                id, user_id, name, color, is_hidden_from_budget, archived_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, 1, "Vacation", None, 0, None, now, now),
        )
        conn.commit()

    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        columns = conn.execute("PRAGMA table_info('tags')").fetchall()
        row = conn.execute(
            "SELECT name, auto_attach_start_date, auto_attach_end_date FROM tags"
        ).fetchone()
        assert "auto_attach_start_date" in [column[1] for column in columns]
        assert "auto_attach_end_date" in [column[1] for column in columns]
        assert row == ("Vacation", None, None)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE tags SET auto_attach_start_date = ? WHERE id = 1",
                ("2026-08-14",),
            )

    get_settings.cache_clear()


def test_tag_filter_visibility_migration_defaults_existing_tags_to_visible(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202608141000")

    now = datetime(2026, 8, 22, 12, 0, 0).isoformat(sep=" ")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO tags (
                id, user_id, name, color, is_hidden_from_budget, archived_at,
                auto_attach_start_date, auto_attach_end_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, 1, "Vacation", None, 0, None, None, None, now, now),
        )
        conn.commit()

    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        columns = conn.execute("PRAGMA table_info('tags')").fetchall()
        row = conn.execute(
            "SELECT name, is_hidden_from_filters FROM tags WHERE id = 1"
        ).fetchone()
        filter_column = next(
            column for column in columns if column[1] == "is_hidden_from_filters"
        )
        assert filter_column[3] == 1
        assert row == ("Vacation", 0)

    get_settings.cache_clear()


def test_transaction_title_migration_backfills_legacy_null_and_blank_notes(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202603011120")

    now = datetime(2026, 3, 8, 12, 0, 0).isoformat(sep=" ")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO categories (
                id, user_id, name, type, color, icon, "order", archived_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, 1, "Groceries", "expense", None, None, 0, None, now, now),
        )
        conn.execute(
            """
            INSERT INTO transactions (
                id, user_id, date, occurred_at, type, is_reimbursement,
                amount_cents, source_currency_code, source_amount_cents,
                fx_rate_micros, fx_rate_date, fx_provider, fx_fetched_at,
                category_id, note, deleted_at, origin_rule_id, occurrence_date,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                1,
                1,
                "2026-03-08",
                now,
                "expense",
                0,
                1_250,
                None,
                None,
                None,
                None,
                None,
                None,
                1,
                None,
                None,
                None,
                None,
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO transactions (
                id, user_id, date, occurred_at, type, is_reimbursement,
                amount_cents, source_currency_code, source_amount_cents,
                fx_rate_micros, fx_rate_date, fx_provider, fx_fetched_at,
                category_id, note, deleted_at, origin_rule_id, occurrence_date,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                2,
                1,
                "2026-03-09",
                now,
                "expense",
                0,
                2_500,
                None,
                None,
                None,
                None,
                None,
                None,
                1,
                "   ",
                None,
                None,
                None,
                now,
                now,
            ),
        )
        conn.commit()

    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, title, description FROM transactions ORDER BY id"
        ).fetchall()

    assert rows == [
        (1, "Untitled transaction", None),
        (2, "Untitled transaction", None),
    ]
    get_settings.cache_clear()


def test_transaction_location_migration_adds_nullable_columns(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202603081100")

    now = datetime(2026, 3, 20, 12, 0, 0).isoformat(sep=" ")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO categories (
                id, user_id, name, type, color, icon, "order", archived_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, 1, "Food", "expense", None, None, 0, None, now, now),
        )
        conn.execute(
            """
            INSERT INTO transactions (
                id, user_id, date, occurred_at, type, is_reimbursement,
                amount_cents, source_currency_code, source_amount_cents,
                fx_rate_micros, fx_rate_date, fx_provider, fx_fetched_at,
                category_id, title, description, deleted_at, origin_rule_id,
                occurrence_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                1,
                1,
                "2026-03-20",
                now,
                "expense",
                0,
                1_800,
                None,
                None,
                None,
                None,
                None,
                None,
                1,
                "Groceries",
                None,
                None,
                None,
                None,
                now,
                now,
            ),
        )
        conn.commit()

    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, latitude, longitude FROM transactions ORDER BY id"
        ).fetchall()

    assert rows == [(1, None, None)]
    get_settings.cache_clear()


def test_fx_quotes_cache_migration_adds_table(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202603201100")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        columns = conn.execute("PRAGMA table_info('fx_quotes')").fetchall()
        indexes = conn.execute("PRAGMA index_list('fx_quotes')").fetchall()

    column_names = [row[1] for row in columns]
    assert column_names == [
        "id",
        "base_currency_code",
        "quote_currency_code",
        "lookup_date",
        "effective_date",
        "rate_micros",
        "provider",
        "fetched_at",
    ]
    assert any(row[1] == "ix_fx_quotes_pair_lookup_date" for row in indexes)
    get_settings.cache_clear()


def test_auth_tables_migration_adds_users_and_auth_sessions(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202603251200")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        user_columns = conn.execute("PRAGMA table_info('users')").fetchall()
        session_columns = conn.execute("PRAGMA table_info('auth_sessions')").fetchall()
        session_indexes = conn.execute("PRAGMA index_list('auth_sessions')").fetchall()

    assert [row[1] for row in user_columns] == [
        "id",
        "username",
        "password_hash",
        "is_admin",
        "created_at",
        "updated_at",
        "assistant_chat_days",
    ]
    assert [row[1] for row in session_columns] == [
        "id",
        "user_id",
        "token_hash",
        "csrf_secret",
        "expires_at",
        "revoked_at",
        "elevated_until",
        "created_at",
        "updated_at",
    ]
    session_index_names = {row[1] for row in session_indexes}
    assert "ix_auth_sessions_user" in session_index_names
    assert "ix_auth_sessions_user_active" in session_index_names
    get_settings.cache_clear()


def test_mobile_auth_sessions_migration_adds_device_session_table(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202605061200")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        columns = conn.execute("PRAGMA table_info('mobile_auth_sessions')").fetchall()
        indexes = conn.execute("PRAGMA index_list('mobile_auth_sessions')").fetchall()

    assert [row[1] for row in columns] == [
        "id",
        "user_id",
        "token_hash",
        "device_id",
        "device_name",
        "expires_at",
        "last_used_at",
        "revoked_at",
        "elevated_until",
        "created_at",
        "updated_at",
    ]
    index_names = {row[1] for row in indexes}
    assert "ix_mobile_auth_sessions_user" in index_names
    assert "ix_mobile_auth_sessions_user_active" in index_names
    get_settings.cache_clear()


def test_bank_row_resolution_and_suggestion_dismissal_migrations_backfill_and_roll_back(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202610111200")
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            INSERT INTO users (id, username, password_hash, is_admin, created_at, updated_at)
            VALUES (1, 'test', 'unused', 0, '2026-10-01', '2026-10-01')
        """)
        conn.execute("""
            INSERT INTO categories (id, user_id, name, type, "order", created_at, updated_at)
            VALUES (1, 1, 'Bakery', 'expense', 0, '2026-10-01', '2026-10-01')
        """)
        conn.execute("""
            INSERT INTO transactions (id, user_id, date, occurred_at, type,
                is_reimbursement, amount_cents, category_id, title, created_at, updated_at)
            VALUES (1, 1, '2026-10-01', '2026-10-01 12:00:00', 'expense',
                0, 550, 1, 'Corner bakery', '2026-10-01', '2026-10-01')
        """)
        for row_id, matched, reviewed in (
            (1, 1, None),
            (2, None, "2026-10-05 09:00:00"),
            (3, None, None),
        ):
            conn.execute(
                """
                INSERT INTO bank_statement_rows (id, user_id, source, account_label,
                    booking_date, amount_cents, currency, raw_description, import_hash,
                    matched_transaction_id, reviewed_at, created_at, updated_at)
                VALUES (?, 1, 'csv', 'Main', '2026-10-01', -550, 'EUR', 'row', ?,
                    ?, ?, '2026-10-01', '2026-10-02 08:00:00')
                """,
                (row_id, f"hash{row_id}", matched, reviewed),
            )

    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT id, resolution, resolved_at, ignore_reason "
            "FROM bank_statement_rows ORDER BY id"
        ).fetchall() == [
            (1, "matched", "2026-10-02 08:00:00", None),
            (2, "ignored", "2026-10-05 09:00:00", None),
            (3, None, None, None),
        ]
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("""
            INSERT INTO categories (id, user_id, name, type, color, "order",
                created_at, updated_at)
            VALUES (2, 1, 'Other', 'expense', 2, 0, '2026-10-01', '2026-10-01')
        """)
        conn.execute(
            "UPDATE transactions SET category_suggestion_dismissed_id = 2 WHERE id = 1"
        )
        conn.execute("DELETE FROM categories WHERE id = 2")
        assert conn.execute(
            "SELECT category_suggestion_dismissed_id FROM transactions"
        ).fetchone() == (None,)

    command.downgrade(cfg, "202610111200")
    with sqlite3.connect(db_path) as conn:
        bank_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(bank_statement_rows)")
        }
        transaction_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(transactions)")
        }
        assert not {"resolution", "resolved_at", "ignore_reason"} & bank_columns
        assert "category_suggestion_dismissed_id" not in transaction_columns
        assert conn.execute("SELECT COUNT(*) FROM bank_statement_rows").fetchone() == (
            3,
        )

    command.upgrade(cfg, "head")
    get_settings.cache_clear()


def test_llm_usage_backend_migration_backfills_runs_and_rolls_back(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202610161300")
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO llm_jobs (id, user_id, feature, status, prompt_version, model,
                input_hash, error, usage_cost_decimal, usage_cost_unit, llm_provider,
                created_at)
            VALUES (?, 1, 'spending_chat', ?, 'assistant', 'm', 'h', ?, ?, ?, ?,
                '2026-10-01')
            """,
            [
                (1, "completed", None, "0.01", "openrouter_credits", "openrouter"),
                (2, "failed", "stream_cancelled", None, None, "anthropic"),
                (3, "failed", "provider timeout", "0.02", "usd", None),
            ],
        )

    command.upgrade(cfg, "head")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT backend, chat_id, status, usage_cost_unit FROM llm_jobs ORDER BY id"
        ).fetchall() == [
            ("openrouter", None, "completed", "usd"),
            ("anthropic", None, "stopped", None),
            (None, None, "failed", "usd"),
        ]

    command.downgrade(cfg, "202610161300")
    with sqlite3.connect(db_path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(llm_jobs)")}
        assert not {"backend", "chat_id"} & columns
        assert conn.execute("SELECT COUNT(*) FROM llm_jobs").fetchone() == (3,)

    command.upgrade(cfg, "head")
    get_settings.cache_clear()


def test_category_color_migration_spreads_slots_evenly_and_rolls_back(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202611281200")
    # 19 expense and 3 income categories for user 1, 5 expense for user 2.
    # Display order runs against id order, and one category is archived.
    categories = [
        (index + 1, 1, f"Expense {index}", "expense", 30 - index, None)
        for index in range(19)
    ]
    categories[4] = (*categories[4][:5], "2026-11-01")
    categories += [
        (20 + index, 1, f"Income {index}", "income", 0, None) for index in range(3)
    ]
    categories += [
        (30 + index, 2, f"Other {index}", "expense", 0, None) for index in range(5)
    ]
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO categories (id, user_id, name, type, "order", archived_at,
                created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, '2026-11-01', '2026-11-01')
            """,
            categories,
        )
        # A hex color that an older version could have stored is replaced too.
        conn.execute("UPDATE categories SET color = '#ffffff' WHERE id = 19")

    command.upgrade(cfg, "head")
    with sqlite3.connect(db_path) as conn:
        colors = dict(conn.execute("SELECT id, color FROM categories"))
        # Display order: the expense with the lowest "order" (id 19) comes first.
        assert [colors[19 - index] for index in range(10)] == [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            1,
            2,
        ]
        for ids in (range(1, 20), range(20, 23), range(30, 35)):
            used = [[colors[i] for i in ids].count(slot) for slot in range(1, 9)]
            assert max(used) - min(used) <= 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE categories SET color = 9 WHERE id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE categories SET color = NULL WHERE id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE categories SET name = 'Expense 1' WHERE id = 1")

    command.downgrade(cfg, "202611281200")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM categories WHERE color IS NULL"
        ).fetchone() == (len(categories),)

    command.upgrade(cfg, "head")
    get_settings.cache_clear()


def test_portfolio_migration_defaults_modules_and_cascades_user_data(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202612021200")
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            INSERT INTO users (id, username, password_hash, is_admin, created_at, updated_at)
            VALUES (1, 'test', 'unused', 0, '2026-12-01', '2026-12-01')
        """)

    command.upgrade(cfg, "head")
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        assert conn.execute(
            "SELECT COUNT(*) FROM portfolio_preferences"
        ).fetchone() == (0,)
        conn.execute("INSERT INTO portfolio_preferences (user_id) VALUES (1)")
        assert conn.execute(
            "SELECT portfolio_enabled, expenses_enabled FROM portfolio_preferences"
        ).fetchone() == (0, 1)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE portfolio_preferences SET expenses_enabled = 0 WHERE user_id = 1"
            )
        conn.execute("INSERT INTO instruments (id, isin) VALUES (1, 'IE00B4L5Y983')")
        assert conn.execute("SELECT symbol_status FROM instruments").fetchone() == (
            "pending",
        )
        conn.execute("INSERT INTO price_daily VALUES (1, '2026-12-01', 101250000)")
        conn.execute(
            "INSERT INTO portfolio_accounts (id, user_id, name) VALUES (1, 1, 'Depot')"
        )
        for row_id, import_hash in ((1, None), (2, None), (3, "h")):
            conn.execute(
                """
                INSERT INTO portfolio_transactions (id, user_id, account_id, kind,
                    occurred_on, instrument_id, quantity_e8, net_cents, import_hash,
                    created_at)
                VALUES (?, 1, 1, 'buy', '2026-12-01', 1, 100000000, -10125, ?,
                    '2026-12-01')
                """,
                (row_id, import_hash),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO portfolio_transactions (user_id, account_id, kind,
                    occurred_on, net_cents, import_hash, created_at)
                VALUES (1, 1, 'fee', '2026-12-01', -100, 'h', '2026-12-01')
                """
            )
        conn.execute(
            "INSERT INTO portfolio_manual_prices (user_id, instrument_id, price_date, "
            "price_micros) VALUES (1, 1, '2026-12-01', 100000000)"
        )
        assert conn.execute("SELECT kind FROM portfolio_accounts").fetchone() == (
            "real",
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE portfolio_accounts SET kind = 'virtual'")
        conn.execute("UPDATE portfolio_accounts SET depot_number = '0123456789'")
        conn.execute(
            """
            INSERT INTO portfolio_holding_snapshots (id, user_id, account_id,
                taken_on, source, content_hash, quantity_decimals, created_at)
            VALUES (1, 1, 1, '2026-12-01', 'consorsbank_csv', 'h', 2, '2026-12-01')
            """
        )
        conn.execute(
            "INSERT INTO portfolio_holding_snapshot_positions VALUES (1, 1, 100000000, 0)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE portfolio_holding_snapshots SET quantity_decimals = 9")
        # A paper depot has no bank number.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE portfolio_accounts SET kind = 'paper'")
        conn.execute(
            "UPDATE portfolio_accounts SET kind = 'paper', depot_number = NULL"
        )
        conn.execute(
            "INSERT INTO portfolio_instrument_settings (user_id, instrument_id, tag) "
            "VALUES (1, 1, 'World')"
        )
        conn.execute(
            "INSERT INTO portfolio_tag_targets (user_id, tag, target_bp) "
            "VALUES (1, 'World', 7000)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE portfolio_tag_targets SET target_bp = 10001")
        # The benchmark goes when its instrument goes; the preferences stay.
        conn.execute("INSERT INTO instruments (id, isin) VALUES (2, 'IE00B5BMR087')")
        conn.execute("UPDATE portfolio_preferences SET benchmark_instrument_id = 2")
        conn.execute("DELETE FROM instruments WHERE id = 2")
        assert conn.execute(
            "SELECT benchmark_instrument_id FROM portfolio_preferences"
        ).fetchone() == (None,)
        conn.execute("DELETE FROM users WHERE id = 1")
        for table in (
            "portfolio_preferences",
            "portfolio_accounts",
            "portfolio_transactions",
            "portfolio_holding_snapshots",
            "portfolio_holding_snapshot_positions",
            "portfolio_manual_prices",
            "portfolio_instrument_settings",
            "portfolio_tag_targets",
        ):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM price_daily").fetchone() == (1,)

    command.downgrade(cfg, "202612021200")
    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert (
            not {
                "instruments",
                "price_daily",
                "portfolio_transactions",
                "portfolio_instrument_settings",
                "portfolio_tag_targets",
            }
            & tables
        )
    get_settings.cache_clear()


def test_fund_type_migration_keeps_notes_and_tags_and_rolls_back(
    monkeypatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "migration.db"
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "202612031200")
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            INSERT INTO users (id, username, password_hash, is_admin, created_at, updated_at)
            VALUES (1, 'test', 'unused', 0, '2026-12-01', '2026-12-01')
        """)
        conn.executemany(
            "INSERT INTO instruments (id, isin) VALUES (?, ?)",
            [(1, "IE00B4L5Y983"), (2, "IE00B5BMR087")],
        )
        conn.executemany(
            "INSERT INTO portfolio_instrument_settings (user_id, instrument_id, tag, "
            "fund_type) VALUES (1, ?, ?, 'equity')",
            [(1, "World"), (2, None)],
        )

    command.upgrade(cfg, "head")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT * FROM portfolio_instrument_settings"
        ).fetchall() == [(1, 1, None, "World")]

    command.downgrade(cfg, "202612031200")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT instrument_id, tag, fund_type FROM portfolio_instrument_settings"
        ).fetchall() == [(1, "World", None)]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE portfolio_instrument_settings SET fund_type = 'bond'")
    get_settings.cache_clear()
