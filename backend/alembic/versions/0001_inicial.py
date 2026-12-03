"""Crea las tablas de cobranza y conversación."""

from alembic import op
import sqlalchemy as sa


revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deudores",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("nombre", sa.String(120), nullable=False),
        sa.Column("rut", sa.String(12), nullable=False, unique=True),
        sa.Column("telefono", sa.String(20), nullable=False),
        sa.Column("email", sa.String(120), nullable=False),
        sa.Column("derivada", sa.Boolean, nullable=False),
    )
    op.create_table(
        "deudas",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("deudor_id", sa.Integer, sa.ForeignKey("deudores.id"), nullable=False),
        sa.Column("acreedor", sa.String(80), nullable=False),
        sa.Column("producto", sa.String(80), nullable=False),
        sa.Column("monto_original", sa.Integer, nullable=False),
        sa.Column("saldo", sa.Integer, nullable=False),
        sa.Column("cuota_minima", sa.Integer, nullable=False),
        sa.Column("vencimiento", sa.Date, nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
    )
    op.create_index("ix_deudas_deudor_id", "deudas", ["deudor_id"])
    op.create_table(
        "gestiones",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("deudor_id", sa.Integer, sa.ForeignKey("deudores.id"), nullable=False),
        sa.Column("canal", sa.String(20), nullable=False),
        sa.Column("creada_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resultado", sa.String(200), nullable=False),
    )
    op.create_index("ix_gestiones_deudor_id", "gestiones", ["deudor_id"])
    op.create_table(
        "mensajes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("deudor_id", sa.Integer, sa.ForeignKey("deudores.id"), nullable=False),
        sa.Column("rol", sa.String(20), nullable=False),
        sa.Column("texto", sa.Text, nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_mensajes_deudor_id", "mensajes", ["deudor_id"])
    op.create_table(
        "promesas",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("deuda_id", sa.Integer, sa.ForeignKey("deudas.id"), nullable=False),
        sa.Column("monto", sa.Integer, nullable=False),
        sa.Column("fecha_compromiso", sa.Date, nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("creada_en", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_promesas_deuda_id", "promesas", ["deuda_id"])
    op.create_table(
        "links_pago",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("deuda_id", sa.Integer, sa.ForeignKey("deudas.id"), nullable=False),
        sa.Column("monto", sa.Integer, nullable=False),
        sa.Column("token", sa.String(40), nullable=False, unique=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_links_pago_deuda_id", "links_pago", ["deuda_id"])


def downgrade() -> None:
    op.drop_table("links_pago")
    op.drop_table("promesas")
    op.drop_table("mensajes")
    op.drop_table("gestiones")
    op.drop_table("deudas")
    op.drop_table("deudores")
