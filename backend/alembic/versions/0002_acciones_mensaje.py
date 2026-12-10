"""Guarda junto a cada mensaje las acciones del turno, incluidos los bloqueos del guardrail."""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("mensajes") as tabla:
        tabla.add_column(sa.Column("acciones", sa.JSON, nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    with op.batch_alter_table("mensajes") as tabla:
        tabla.drop_column("acciones")
