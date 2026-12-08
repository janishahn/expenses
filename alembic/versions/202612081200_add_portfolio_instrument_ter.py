"""Add a TER per fund to the portfolio instrument settings.

The TER is the fund's yearly cost as a fraction of its value × 10^5, so
0.075 % is 75.
"""

import sqlalchemy as sa

from alembic import op

revision = "202612081200"
down_revision = "202612031200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("portfolio_instrument_settings") as batch_op:
        batch_op.add_column(sa.Column("ter_e5", sa.Integer()))
        batch_op.create_check_constraint(
            "ck_portfolio_instrument_settings_ter",
            "ter_e5 IS NULL OR (ter_e5 >= 0 AND ter_e5 <= 100000)",
        )


def downgrade() -> None:
    with op.batch_alter_table("portfolio_instrument_settings") as batch_op:
        batch_op.drop_constraint("ck_portfolio_instrument_settings_ter", type_="check")
        batch_op.drop_column("ter_e5")
