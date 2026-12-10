"""Add CFDs in paper depots: market series without an ISIN, their closes, the
positions, and their fees."""

import sqlalchemy as sa

from alembic import op

revision = "202612111200"
down_revision = "202612101200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_series",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("synced_through", sa.Date()),
        sa.UniqueConstraint("symbol", name="uq_market_series_symbol"),
    )
    op.create_table(
        "market_series_closes",
        sa.Column(
            "series_id",
            sa.Integer(),
            sa.ForeignKey("market_series.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("trade_date", sa.Date(), primary_key=True),
        sa.Column("close_micros", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("close_micros > 0", name="ck_market_series_closes_close"),
    )
    op.create_table(
        "portfolio_cfds",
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
            index=True,
        ),
        sa.Column(
            "series_id",
            sa.Integer(),
            sa.ForeignKey("market_series.id"),
            nullable=False,
        ),
        sa.Column("direction", sa.String(5), nullable=False),
        sa.Column("units_e8", sa.BigInteger(), nullable=False),
        sa.Column("open_price_micros", sa.BigInteger(), nullable=False),
        sa.Column("opened_on", sa.Date(), nullable=False),
        sa.Column("margin_cents", sa.BigInteger(), nullable=False),
        sa.Column("margin_currency", sa.String(3), nullable=False),
        sa.Column("closed_on", sa.Date()),
        sa.Column("close_price_micros", sa.BigInteger()),
        sa.Column("note", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "direction in ('long', 'short')", name="ck_portfolio_cfds_direction"
        ),
        sa.CheckConstraint("units_e8 > 0", name="ck_portfolio_cfds_units"),
        sa.CheckConstraint(
            "open_price_micros > 0", name="ck_portfolio_cfds_open_price"
        ),
        sa.CheckConstraint("margin_cents > 0", name="ck_portfolio_cfds_margin"),
        sa.CheckConstraint(
            "(closed_on IS NULL) = (close_price_micros IS NULL)",
            name="ck_portfolio_cfds_close",
        ),
        sa.CheckConstraint(
            "close_price_micros IS NULL OR close_price_micros > 0",
            name="ck_portfolio_cfds_close_price",
        ),
        sa.CheckConstraint(
            "closed_on IS NULL OR closed_on >= opened_on",
            name="ck_portfolio_cfds_close_after_open",
        ),
    )
    op.create_table(
        "portfolio_cfd_fees",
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
            index=True,
        ),
        sa.Column(
            "series_id",
            sa.Integer(),
            sa.ForeignKey("market_series.id"),
            nullable=False,
        ),
        sa.Column("charged_on", sa.Date(), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.CheckConstraint("amount_cents > 0", name="ck_portfolio_cfd_fees_amount"),
    )


def downgrade() -> None:
    op.drop_table("portfolio_cfd_fees")
    op.drop_table("portfolio_cfds")
    op.drop_table("market_series_closes")
    op.drop_table("market_series")
