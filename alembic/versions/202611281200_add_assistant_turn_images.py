"""Keep the images sent with Assistant questions."""

import sqlalchemy as sa

from alembic import op

revision = "202611281200"
down_revision = "202611161200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_turn_images",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "turn_id",
            sa.Integer(),
            sa.ForeignKey("assistant_turns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("data", sa.LargeBinary(), nullable=False),
    )
    op.create_index(
        "ix_assistant_turn_images_turn_id", "assistant_turn_images", ["turn_id"]
    )


def downgrade() -> None:
    op.drop_table("assistant_turn_images")
