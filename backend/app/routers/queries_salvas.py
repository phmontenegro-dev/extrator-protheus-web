"""
Queries SQL salvas pelo usuário.

Cada usuário vê, lê, edita e apaga só as suas. Admin NÃO é exceção aqui:
é intencional que até admin só mexa nas próprias queries (se precisar ver
outro, usa o banco).

Endpoints (todos exigem auth):
    GET    /queries-salvas            → lista as suas (ordem: atualizado DESC)
    POST   /queries-salvas            → cria
    GET    /queries-salvas/{id}       → abre (detalhe completo)
    PUT    /queries-salvas/{id}       → atualiza (upsert por id)
    DELETE /queries-salvas/{id}       → apaga
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import get_usuario_atual
from app.database import get_db
from app.models.query_salva import QuerySalva
from app.models.usuario import Usuario
from app.schemas.query_salva import (
    QuerySalvaDetalhe,
    QuerySalvaPayload,
    QuerySalvaResumo,
)

router = APIRouter(prefix="/queries-salvas", tags=["queries-salvas"])


def _buscar_do_usuario(db: Session, qid: int, usuario: Usuario) -> QuerySalva:
    """Carrega a query garantindo que pertence ao usuário logado. 404 se não."""
    q = db.get(QuerySalva, qid)
    if q is None or q.usuario_id != usuario.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Query salva não encontrada.",
        )
    return q


@router.get("", response_model=list[QuerySalvaResumo])
def listar(
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_atual),
) -> list[QuerySalva]:
    stmt = (
        select(QuerySalva)
        .where(QuerySalva.usuario_id == usuario.id)
        .order_by(QuerySalva.atualizado_em.desc())
    )
    return list(db.scalars(stmt).all())


@router.get("/{qid}", response_model=QuerySalvaDetalhe)
def abrir(
    qid: int,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_atual),
) -> QuerySalva:
    return _buscar_do_usuario(db, qid, usuario)


@router.post("", response_model=QuerySalvaDetalhe, status_code=status.HTTP_201_CREATED)
def criar(
    payload: QuerySalvaPayload,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_atual),
) -> QuerySalva:
    q = QuerySalva(
        usuario_id=usuario.id,
        nome=payload.nome.strip(),
        descricao=(payload.descricao or "").strip() or None,
        sql_texto=payload.sql_texto,
        parametros_json=payload.parametros_json or {},
    )
    db.add(q)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Você já tem uma query com o nome '{payload.nome}'.",
        )
    db.refresh(q)
    return q


@router.put("/{qid}", response_model=QuerySalvaDetalhe)
def atualizar(
    qid: int,
    payload: QuerySalvaPayload,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_atual),
) -> QuerySalva:
    q = _buscar_do_usuario(db, qid, usuario)
    q.nome = payload.nome.strip()
    q.descricao = (payload.descricao or "").strip() or None
    q.sql_texto = payload.sql_texto
    q.parametros_json = payload.parametros_json or {}
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Você já tem uma query com o nome '{payload.nome}'.",
        )
    db.refresh(q)
    return q


@router.delete("/{qid}", status_code=status.HTTP_204_NO_CONTENT)
def excluir(
    qid: int,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_atual),
) -> None:
    q = _buscar_do_usuario(db, qid, usuario)
    db.delete(q)
    db.commit()
