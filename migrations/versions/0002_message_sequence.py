"""add deterministic message sequence

Revision ID: 0002_message_sequence
Revises: 0001_initial
Create Date: 2027-01-01 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_message_sequence"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chat_messages",
        sa.Column("sequence", sa.Integer(), nullable=True),
    )
    op.execute(
        """
        WITH ordered AS (
            SELECT
                id,
                ROW_NUMBER() OVER (
                    PARTITION BY session_id
                    ORDER BY created_at ASC, id ASC
                ) AS rn
            FROM chat_messages
        )
        UPDATE chat_messages AS messages
        SET sequence = ordered.rn
        FROM ordered
        WHERE messages.id = ordered.id
        """
    )
    op.alter_column(
        "chat_messages",
        "sequence",
        existing_type=sa.Integer(),
        nullable=False,
    )
    op.create_unique_constraint(
        "uq_chat_messages_session_id_sequence",
        "chat_messages",
        ["session_id", "sequence"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_chat_messages_session_id_sequence",
        "chat_messages",
        type_="unique",
    )
    op.drop_column("chat_messages", "sequence")
