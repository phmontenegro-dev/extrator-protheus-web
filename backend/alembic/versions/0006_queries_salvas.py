"""queries_salvas (Etapa 13 — Editor SQL melhorado)

Revision ID: 0006_queries_salvas
Revises: 0005_jobs_heartbeat
Create Date: 2026-12-07

Cria a tabela queries_salvas: cada usuário salva suas próprias queries de
SQL livre (nome, descrição opcional, texto do SELECT e um blob JSONB de
parâmetros/estado da UI pra restaurar quando reabrir).

Unicidade: (usuario_id, nome) — dois usuários podem ter queries com o
mesmo nome, mas um usuário não pode ter duas iguais.

ON DELETE CASCADE no usuário: se o usuário for apagado, as queries vão
junto.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0006_queries_salvas"
down_revision: Union[str, None] = "0005_jobs_heartbeat"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "queries_salvas",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "usuario_id", sa.Integer(),
            sa.ForeignKey("usuarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("nome", sa.String(length=150), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("sql_texto", sa.Text(), nullable=False),
        sa.Column("parametros_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.Column(
            "atualizado_em", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("usuario_id", "nome", name="uq_queries_salvas_usuario_nome"),
    )
    op.create_index("ix_queries_salvas_usuario_id", "queries_salvas", ["usuario_id"])


def downgrade() -> None:
    op.drop_index("ix_queries_salvas_usuario_id", table_name="queries_salvas")
    op.drop_table("queries_salvas")
