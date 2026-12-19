"""Add audio_file_id and audio_kind to pending_approvals (audio owner DM).

Revision ID: 040_approval_audio_file_id
Revises: 039_vip_links
Create Date: 2026-12-19

When an inbound VIP message carries a voice note, audio file, or video note,
the approval DM sent to the owner attaches that same media (Telegram file_id)
so she can hear what Diana received. Both columns are nullable — NULL keeps
the classic text-only approval behavior byte-for-byte.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "040_approval_audio_file_id"
down_revision: str | Sequence[str] | None = "039_vip_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    op.add_column(
        "pending_approvals",
        sa.Column("audio_file_id", sa.Text(), nullable=True),
    )
    op.add_column(
        "pending_approvals",
        sa.Column("audio_kind", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    op.drop_column("pending_approvals", "audio_kind")
    op.drop_column("pending_approvals", "audio_file_id")
