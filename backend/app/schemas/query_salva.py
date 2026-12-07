"""Schemas Pydantic pra queries SQL salvas."""
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class QuerySalvaPayload(BaseModel):
    """Payload de create/update. Nome obrigatório, limite de tamanho no SQL
    igual ao do sql_livre (50k chars)."""
    nome: str = Field(min_length=1, max_length=150)
    descricao: Optional[str] = Field(default=None, max_length=2000)
    sql_texto: str = Field(min_length=1, max_length=50_000)
    parametros_json: Optional[dict[str, Any]] = None


class QuerySalvaResumo(BaseModel):
    """Resumo pra listagem (sem o sql_texto completo)."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    descricao: Optional[str]
    atualizado_em: datetime
    criado_em: datetime


class QuerySalvaDetalhe(BaseModel):
    """Detalhe completo quando o usuário abre uma query."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    descricao: Optional[str]
    sql_texto: str
    parametros_json: Optional[dict[str, Any]]
    criado_em: datetime
    atualizado_em: datetime
