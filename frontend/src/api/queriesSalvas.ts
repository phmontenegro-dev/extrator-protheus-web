import { api } from './client'

/**
 * Cliente da API /queries-salvas — queries SQL do próprio usuário.
 *
 * Só o autor vê, edita e apaga as suas (admin não é exceção).
 */

export type QuerySalvaResumo = {
  id: number
  nome: string
  descricao: string | null
  atualizado_em: string   // ISO datetime
  criado_em: string
}

export type ParametrosQuery = {
  // Começa com o que a UI do Código SQL hoje expõe. Campo é
  // extensível — binds ":data_inicio" etc. podem ir aqui depois sem mudar
  // o schema do banco.
  limite_preview?: number
  nome_arquivo?: string
  [k: string]: unknown
}

export type QuerySalvaDetalhe = QuerySalvaResumo & {
  sql_texto: string
  parametros_json: ParametrosQuery | null
}

export type QuerySalvaPayload = {
  nome: string
  descricao?: string | null
  sql_texto: string
  parametros_json?: ParametrosQuery | null
}

export async function listarQueriesSalvas(): Promise<QuerySalvaResumo[]> {
  const r = await api.get<QuerySalvaResumo[]>('/queries-salvas')
  return r.data
}

export async function abrirQuerySalva(id: number): Promise<QuerySalvaDetalhe> {
  const r = await api.get<QuerySalvaDetalhe>(`/queries-salvas/${id}`)
  return r.data
}

export async function criarQuerySalva(
  payload: QuerySalvaPayload,
): Promise<QuerySalvaDetalhe> {
  const r = await api.post<QuerySalvaDetalhe>('/queries-salvas', payload)
  return r.data
}

export async function atualizarQuerySalva(
  id: number,
  payload: QuerySalvaPayload,
): Promise<QuerySalvaDetalhe> {
  const r = await api.put<QuerySalvaDetalhe>(`/queries-salvas/${id}`, payload)
  return r.data
}

export async function excluirQuerySalva(id: number): Promise<void> {
  await api.delete(`/queries-salvas/${id}`)
}
