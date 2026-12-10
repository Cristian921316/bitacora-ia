"""Cortes mensuales de pagos: historial de qué casas estaban al día en cada mes.

- cortes: un registro por mes (periodo único, p. ej. «Nov2026»). Una vez creado no se vuelve a subir.
- corte_casas: el estado (al día / impago) de cada casa en ese corte.
Solo se agregan tablas nuevas: los datos existentes no cambian.

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cortes",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("periodo", sa.String(7), nullable=False, unique=True),
        sa.Column("anio", sa.Integer, nullable=False),
        sa.Column("mes", sa.Integer, nullable=False),
        sa.Column("creado_por", sa.String(50), nullable=False),
        sa.Column("creado_en", sa.String(19), nullable=False),
        sa.Column("archivo", sa.String(200)),
        sa.Column("filas_archivo", sa.Integer, nullable=False, server_default="0"),
        sa.Column("casas_al_dia", sa.Integer, nullable=False, server_default="0"),
        sa.Column("casas_impago", sa.Integer, nullable=False, server_default="0"),
        sa.Column("no_reconocidas", sa.Integer, nullable=False, server_default="0"),
        sa.Column("modifico_estado", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("detalle_no_reconocidas", sa.Text),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "corte_casas",
        sa.Column("corte_id", sa.Integer, sa.ForeignKey("cortes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("clave", sa.String(200), primary_key=True),
        sa.Column("casa", sa.String(200), nullable=False),
        sa.Column("al_dia", sa.Boolean, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("corte_casas")
    op.drop_table("cortes")
