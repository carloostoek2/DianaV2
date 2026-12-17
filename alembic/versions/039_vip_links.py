"""Cuentas vinculadas: una misma persona con dos cuentas VIP.

Revision ID: 039_vip_links
Revises: 038_policy_topics
Create Date: 2026-12-15

Un VIP se suscribió con dos cuentas de Telegram y salta entre ventanas a mitad
de conversación. Para el bot cada cuenta era una persona distinta: la ventana B
no veía lo que se habló en la ventana A.

`vip_links` declara, por decisión explícita de la dueña, que una cuenta
secundaria es la misma persona que una principal. Un nivel solamente: la
secundaria apunta a la principal y una principal no puede ser secundaria de
otra (lo garantiza el repositorio). La PK sobre `secondary_vip_id` impide que
una cuenta tenga dos principales.

Nada se copia ni se mueve: cada cuenta conserva sus filas. La lectura de
contexto (historial, memoria, perfil) une el grupo mientras el vínculo exista;
borrar la fila deshace el efecto por completo.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "039_vip_links"
down_revision: str | Sequence[str] | None = "038_policy_topics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    op.create_table(
        "vip_links",
        sa.Column(
            "secondary_vip_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vips.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "primary_vip_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vips.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "secondary_vip_id <> primary_vip_id", name="ck_vip_links_distinct"
        ),
    )
    op.create_index("ix_vip_links_primary_vip_id", "vip_links", ["primary_vip_id"])


def downgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    op.drop_index("ix_vip_links_primary_vip_id", table_name="vip_links")
    op.drop_table("vip_links")
