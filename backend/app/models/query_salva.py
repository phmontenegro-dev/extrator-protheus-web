"""
Queries SQL salvas pelo usuário.

Cada usuário tem seu conjunto de queries: só o autor vê, edita e apaga as
suas. A unicidade do nome é por usuário (dois usuários diferentes podem
ter uma query chamada "Minha query" ao mesmo tempo).

Pedro 2026-12-07: compartilhar com área/equipe fica pra depois; a sala já
suporta uma extensão via usuario_id → area_id + flag "publica".
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class QuerySalva(Base):
    """
    Uma query SQL salva pelo usuário. Só visível pro autor.

    `parametros_json` guarda o estado da UI do Código SQL no momento do
    save (limite_preview escolhido, nome do arquivo sugerido, etc.) —
    serve de base pra, no futuro, suportar binds :data_inicio, :filial e
    outros parâmetros reaproveitáveis.
    """
    __tablename__ = "queries_salvas"
    __table_args__ = (
        UniqueConstraint("usuario_id", "nome", name="uq_queries_salvas_usuario_nome"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Nome é obrigatório — unicidade por usuário.
    nome: Mapped[str] = mapped_column(String(150), nullable=False)
    descricao: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    sql_texto: Mapped[str] = mapped_column(Text, nullable=False)

    # Parâmetros/estado associados à query (limite_preview, nome_arquivo,
    # mapa de binds no futuro). Começa como {}.
    parametros_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(), onupdate=func.now(),
    )

    def __repr__(self) -> str:
        return f"<QuerySalva id={self.id} usuario_id={self.usuario_id} nome={self.nome!r}>"
