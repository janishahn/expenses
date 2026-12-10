"""Drop the fund type of portfolio instrument settings with the Vorabpauschale
estimate it served. Settings left with no note and no tag go too."""

import sqlalchemy as sa

from alembic import op

revision = "202612101200"
down_revision = "202612031200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "DELETE FROM portfolio_instrument_settings WHERE note IS NULL AND tag IS NULL"
    )
    with op.batch_alter_table("portfolio_instrument_settings") as batch_op:
        batch_op.drop_constraint(
            "ck_portfolio_instrument_settings_fund_type", type_="check"
        )
        batch_op.drop_column("fund_type")


def downgrade() -> None:
    with op.batch_alter_table("portfolio_instrument_settings") as batch_op:
        batch_op.add_column(sa.Column("fund_type", sa.String(20)))
        batch_op.create_check_constraint(
            "ck_portfolio_instrument_settings_fund_type",
            "fund_type IS NULL OR fund_type in ('equity', 'mixed', 'real_estate', "
            "'foreign_real_estate', 'other')",
        )
