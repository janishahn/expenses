"""Store each category's color as a palette slot from 1 to 8.

Existing categories get slots per user and type in display order, each taking
the least used slot so far (the lowest on a tie).
"""

import sqlalchemy as sa

from alembic import op

revision = "202612021200"
down_revision = "202611281200"
branch_labels = None
depends_on = None

SLOTS = 8


def upgrade() -> None:
    with op.batch_alter_table("categories") as batch_op:
        batch_op.alter_column(
            "color",
            existing_type=sa.String(7),
            type_=sa.Integer(),
            existing_nullable=True,
        )
    conn = op.get_bind()
    rows = conn.execute(
        sa.text('SELECT id, user_id, type FROM categories ORDER BY "order", id')
    ).all()
    usage: dict[tuple[int, str], list[int]] = {}
    for category_id, user_id, category_type in rows:
        counts = usage.setdefault((user_id, category_type), [0] * SLOTS)
        slot = counts.index(min(counts))
        counts[slot] += 1
        conn.execute(
            sa.text("UPDATE categories SET color = :color WHERE id = :id"),
            {"color": slot + 1, "id": category_id},
        )
    with op.batch_alter_table("categories") as batch_op:
        batch_op.alter_column("color", existing_type=sa.Integer(), nullable=False)
        batch_op.create_check_constraint(
            "ck_category_color_slot", f"color BETWEEN 1 AND {SLOTS}"
        )


def downgrade() -> None:
    with op.batch_alter_table("categories") as batch_op:
        batch_op.drop_constraint("ck_category_color_slot", type_="check")
        batch_op.alter_column(
            "color",
            existing_type=sa.Integer(),
            type_=sa.String(7),
            nullable=True,
        )
    op.execute("UPDATE categories SET color = NULL")
