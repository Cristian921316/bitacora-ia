"""Auditoría de las búsquedas de casa que hace la garita en «visita sin aviso».

Tabla nueva `busquedas_garita` (quién, cuándo, qué Mz/Villa escribió y qué resultado tuvo). No guarda nombres ni celulares
de residentes. Los datos existentes no cambian.

Revision ID: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "busquedas_garita",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("fecha_hora", sa.String(19), nullable=False),
        sa.Column("usuario", sa.String(50), nullable=False),
        sa.Column("mz", sa.String(50), nullable=False),
        sa.Column("villa", sa.String(50), nullable=False),
        sa.Column("casa", sa.String(200), nullable=False),       # lo que escribió: «Mz X Villa Y»
        sa.Column("casa_encontrada", sa.String(200)),            # la casa registrada, si coincidió una sola
        sa.Column("resultado", sa.String(20), nullable=False),   # ENCONTRADA | VARIAS | NO_EXISTE | NO_AL_DIA
        sa.Column("coincidencias", sa.Integer, nullable=False, server_default="0"),
        sa.CheckConstraint("resultado IN ('ENCONTRADA','VARIAS','NO_EXISTE','NO_AL_DIA')", name="ck_busquedas_resultado"),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_busquedas_fecha", "busquedas_garita", ["fecha_hora"])


def downgrade() -> None:
    op.drop_index("idx_busquedas_fecha", table_name="busquedas_garita")
    op.drop_table("busquedas_garita")
