"""Add portfolio tracking: instruments, daily prices, depots and their ledger,
holdings snapshots from bank files, and per-user security settings and tag
targets.

Existing users get no preferences row, which means expenses on and portfolio off.
"""

import sqlalchemy as sa

from alembic import op

revision = "202612031200"
down_revision = "202612021200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("isin", sa.String(12), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("kind", sa.String(10)),
        sa.Column("yahoo_symbol", sa.String(32)),
        sa.Column(
            "symbol_status", sa.String(12), nullable=False, server_default="pending"
        ),
        sa.Column("symbol_checked_at", sa.DateTime()),
        sa.Column("prices_synced_through", sa.Date()),
        sa.Column("logo_png", sa.LargeBinary()),
        sa.Column("logo_checked_at", sa.DateTime()),
        sa.Column("wkn", sa.String(6)),
        sa.UniqueConstraint("isin", name="uq_instruments_isin"),
        sa.CheckConstraint(
            "kind IS NULL OR kind in ('stock', 'etf', 'fund', 'etc', 'other')",
            name="ck_instruments_kind",
        ),
        sa.CheckConstraint(
            "symbol_status in ('pending', 'resolved', 'unresolved')",
            name="ck_instruments_symbol_status",
        ),
    )
    op.create_index("ix_instruments_wkn", "instruments", ["wkn"])
    op.create_table(
        "price_daily",
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("trade_date", sa.Date(), primary_key=True),
        sa.Column("close_micros", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("close_micros > 0", name="ck_price_daily_close"),
    )
    op.create_table(
        "instrument_splits",
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("split_on", sa.Date(), primary_key=True),
        sa.Column("numerator", sa.Integer(), nullable=False),
        sa.Column("denominator", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "numerator > 0 AND denominator > 0", name="ck_instrument_splits_ratio"
        ),
    )
    op.create_table(
        "portfolio_preferences",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "portfolio_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "expenses_enabled", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("phone_tabs_json", sa.Text(), nullable=True),
        sa.Column(
            "benchmark_instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
        ),
        sa.CheckConstraint(
            "portfolio_enabled OR expenses_enabled",
            name="ck_portfolio_preferences_one_module",
        ),
    )
    op.create_table(
        "portfolio_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("institution", sa.String(120)),
        sa.Column("archived_at", sa.DateTime()),
        sa.Column("kind", sa.String(10), nullable=False, server_default="real"),
        sa.Column("depot_number", sa.String(40)),
        sa.UniqueConstraint("user_id", "name", name="uq_portfolio_accounts_user_name"),
        sa.UniqueConstraint(
            "user_id", "depot_number", name="uq_portfolio_accounts_user_depot_number"
        ),
        sa.CheckConstraint(
            "kind in ('real', 'paper')", name="ck_portfolio_accounts_kind"
        ),
        sa.CheckConstraint(
            "kind = 'real' OR depot_number IS NULL",
            name="ck_portfolio_accounts_paper_depot_number",
        ),
    )
    op.create_table(
        "portfolio_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("portfolio_accounts.id"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id")),
        sa.Column("quantity_e8", sa.BigInteger()),
        sa.Column("price_micros", sa.BigInteger()),
        sa.Column("gross_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fee_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tax_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("net_cents", sa.Integer(), nullable=False),
        sa.Column("split_numerator", sa.Integer()),
        sa.Column("split_denominator", sa.Integer()),
        sa.Column("carried_cost_cents", sa.Integer()),
        sa.Column("carried_acquired_on", sa.Date()),
        sa.Column("source", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("import_hash", sa.String(64)),
        sa.Column("note", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "account_id", "import_hash", name="uq_portfolio_transactions_account_hash"
        ),
        sa.CheckConstraint(
            "kind in ('buy', 'sell', 'dividend', 'fee', 'tax', "
            "'transfer_in', 'transfer_out', 'split')",
            name="ck_portfolio_transactions_kind",
        ),
        sa.CheckConstraint(
            "source in ('manual', 'csv', 'consorsbank_pdf', 'ing_pdf')",
            name="ck_portfolio_transactions_source",
        ),
        sa.CheckConstraint(
            "gross_cents >= 0 AND fee_cents >= 0",
            name="ck_portfolio_transactions_magnitudes",
        ),
    )
    op.create_index(
        "ix_portfolio_transactions_user_date",
        "portfolio_transactions",
        ["user_id", "occurred_on"],
    )
    op.create_index(
        "ix_portfolio_transactions_account_date",
        "portfolio_transactions",
        ["account_id", "occurred_on"],
    )
    op.create_index(
        "ix_portfolio_transactions_instrument",
        "portfolio_transactions",
        ["instrument_id"],
    )
    op.create_table(
        "portfolio_holding_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("portfolio_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("taken_on", sa.Date(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("quantity_decimals", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "account_id",
            "content_hash",
            name="uq_portfolio_holding_snapshots_account_hash",
        ),
        sa.CheckConstraint(
            "source in ('consorsbank_csv')",
            name="ck_portfolio_holding_snapshots_source",
        ),
        sa.CheckConstraint(
            "quantity_decimals >= 0 AND quantity_decimals <= 8",
            name="ck_portfolio_holding_snapshots_decimals",
        ),
    )
    op.create_table(
        "portfolio_holding_snapshot_positions",
        sa.Column(
            "snapshot_id",
            sa.Integer(),
            sa.ForeignKey("portfolio_holding_snapshots.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id"),
            primary_key=True,
        ),
        sa.Column("quantity_e8", sa.BigInteger(), nullable=False),
        sa.Column("cost_cents", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "quantity_e8 > 0 AND cost_cents >= 0",
            name="ck_portfolio_holding_snapshot_positions_amounts",
        ),
    )
    op.create_index(
        "ix_portfolio_holding_snapshot_positions_instrument",
        "portfolio_holding_snapshot_positions",
        ["instrument_id"],
    )
    op.create_table(
        "portfolio_manual_prices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id"),
            nullable=False,
        ),
        sa.Column("price_date", sa.Date(), nullable=False),
        sa.Column("price_micros", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint(
            "user_id",
            "instrument_id",
            "price_date",
            name="uq_portfolio_manual_prices_user_instrument_date",
        ),
        sa.CheckConstraint("price_micros > 0", name="ck_portfolio_manual_prices_price"),
    )
    op.create_table(
        "portfolio_instrument_settings",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("note", sa.Text()),
        sa.Column("tag", sa.String(60)),
        sa.Column("fund_type", sa.String(20)),
        sa.CheckConstraint(
            "fund_type IS NULL OR fund_type in ('equity', 'mixed', 'real_estate', "
            "'foreign_real_estate', 'other')",
            name="ck_portfolio_instrument_settings_fund_type",
        ),
    )
    op.create_table(
        "portfolio_tag_targets",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("tag", sa.String(60), primary_key=True),
        sa.Column("target_bp", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "target_bp >= 0 AND target_bp <= 10000",
            name="ck_portfolio_tag_targets_target",
        ),
    )


def downgrade() -> None:
    op.drop_table("portfolio_tag_targets")
    op.drop_table("portfolio_instrument_settings")
    op.drop_table("portfolio_manual_prices")
    op.drop_table("portfolio_holding_snapshot_positions")
    op.drop_table("portfolio_holding_snapshots")
    op.drop_table("portfolio_transactions")
    op.drop_table("portfolio_accounts")
    op.drop_table("portfolio_preferences")
    op.drop_table("instrument_splits")
    op.drop_table("price_daily")
    op.drop_table("instruments")
