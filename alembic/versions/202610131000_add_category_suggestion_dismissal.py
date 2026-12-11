"""Remember a dismissed local category suggestion per transaction."""

from alembic import op

revision = "202610131000"
down_revision = "202610111200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE transactions ADD COLUMN category_suggestion_dismissed_id "
        "INTEGER REFERENCES categories (id) ON DELETE SET NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("category_suggestion_dismissed_id")
