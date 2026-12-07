import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  AlertCircle,
  AlertTriangle,
  ChevronLeft,
  Download,
  FileCode2,
  Play,
  Plus,
  Save,
  Sparkles,
  TerminalSquare,
  Trash2,
} from 'lucide-react'
import { format as formatSql } from 'sql-formatter'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import SqlEditor from '../components/SqlEditor'
import { executarSql, SqlExecutarResponse } from '../api/sqlLivre'
import { criarJobSql } from '../api/jobs'
import {
  abrirQuerySalva,
  atualizarQuerySalva,
  criarQuerySalva,
  excluirQuerySalva,
  listarQueriesSalvas,
  QuerySalvaDetalhe,
  QuerySalvaResumo,
} from '../api/queriesSalvas'
import { mensagemErro } from '../api/client'
import { useToast } from '../lib/toast'
import { cn } from '../lib/utils'

/**
 * Tela de execução de SQL livre + biblioteca de queries salvas do usuário.
 *
 * Layout:
 *   - Sidebar esquerda: lista das queries do próprio usuário + "Nova".
 *   - Direita: editor CodeMirror 6 (syntax highlight SQL) + nome/descrição,
 *     botões Salvar / Formatar / Executar / Baixar CSV, resultado abaixo.
 *
 * Fluxo:
 *   1. Usuário escreve um SELECT no editor (ou abre uma query salva)
 *   2. Executar → POST /sql-livre/executar → preview (até 500 linhas)
 *   3. Baixar CSV completo → enfileira um job
 *   4. Salvar → cria/atualiza a query no banco (visível só pro autor)
 */

const LIMITE_PREVIEW_DEFAULT = 500

export default function CodigoSql() {
  const navigate = useNavigate()
  const { toast } = useToast()

  // ---- Estado do editor ----
  const [sql, setSql] = useState('')
  const [nome, setNome] = useState('')
  const [descricao, setDescricao] = useState('')
  const [queryAtualId, setQueryAtualId] = useState<number | null>(null)
  // Baseline pra calcular "dirty" (se mudou desde o último save/open).
  const [baseline, setBaseline] = useState<{ sql: string; nome: string; descricao: string } | null>(null)

  // ---- Estado da execução ----
  const [resultado, setResultado] = useState<SqlExecutarResponse | null>(null)
  const [erro, setErro] = useState<string | null>(null)
  const [executando, setExecutando] = useState(false)
  const [baixando, setBaixando] = useState(false)
  const [salvando, setSalvando] = useState(false)

  // ---- Estado da biblioteca ----
  const [biblioteca, setBiblioteca] = useState<QuerySalvaResumo[]>([])
  const [carregandoBiblioteca, setCarregandoBiblioteca] = useState(true)

  const inputNomeRef = useRef<HTMLInputElement | null>(null)

  // Recarrega a biblioteca ao montar e após cada CRUD.
  const recarregarBiblioteca = useCallback(async () => {
    setCarregandoBiblioteca(true)
    try {
      const lista = await listarQueriesSalvas()
      setBiblioteca(lista)
    } catch (e) {
      toast({
        title: 'Falha ao carregar suas queries',
        description: mensagemErro(e, 'Tente recarregar a página.'),
        variant: 'destructive',
      })
    } finally {
      setCarregandoBiblioteca(false)
    }
  }, [toast])

  useEffect(() => {
    recarregarBiblioteca()
  }, [recarregarBiblioteca])

  const dirty = useMemo(() => {
    if (!baseline) return !!(sql || nome || descricao)
    return (
      sql !== baseline.sql ||
      nome !== baseline.nome ||
      descricao !== baseline.descricao
    )
  }, [sql, nome, descricao, baseline])

  // ---- Executar ----
  const executar = useCallback(async () => {
    if (!sql.trim()) {
      setErro('Digite um SQL antes de executar.')
      return
    }
    setErro(null)
    setResultado(null)
    setExecutando(true)
    try {
      const r = await executarSql(sql, LIMITE_PREVIEW_DEFAULT)
      setResultado(r)
      toast({
        title: 'Consulta executada',
        description: `${r.total} linha(s) em ${(r.duracao_ms / 1000).toFixed(1)}s${r.truncado ? ' (truncado)' : ''}`,
        variant: 'success',
      })
    } catch (e) {
      const msg = mensagemErro(e, 'Falha na consulta.')
      setErro(msg)
      toast({
        title: 'Falha na execução',
        description: msg,
        variant: 'destructive',
      })
    } finally {
      setExecutando(false)
    }
  }, [sql, toast])

  // ---- Baixar CSV completo (via job) ----
  const baixar = async () => {
    if (!sql.trim()) {
      setErro('Digite um SQL antes de baixar.')
      return
    }
    setErro(null)
    setBaixando(true)
    try {
      const r = await criarJobSql(sql)
      toast({
        title: 'Job criado',
        description: 'Acompanhe o progresso em "Meus jobs".',
        variant: 'success',
      })
      navigate(`/jobs?focus=${encodeURIComponent(r.job_id)}`)
    } catch (e) {
      const msg = mensagemErro(e, 'Falha ao enviar o job.')
      setErro(msg)
      toast({ title: 'Não foi possível enviar', description: msg, variant: 'destructive' })
      setBaixando(false)
    }
  }

  // ---- Formatar SQL ----
  const formatar = () => {
    if (!sql.trim()) return
    try {
      const formatado = formatSql(sql, {
        language: 'plsql',   // melhor opção pra Oracle no sql-formatter
        tabWidth: 2,
        keywordCase: 'upper',
        linesBetweenQueries: 2,
      })
      setSql(formatado)
    } catch (e) {
      toast({
        title: 'Não foi possível formatar',
        description: mensagemErro(e, 'O SQL pode ter sintaxe inválida.'),
        variant: 'destructive',
      })
    }
  }

  // ---- CRUD da biblioteca ----
  const novaQuery = () => {
    if (dirty && !confirm('Há alterações não salvas no editor. Descartar?')) return
    setSql('')
    setNome('')
    setDescricao('')
    setQueryAtualId(null)
    setBaseline({ sql: '', nome: '', descricao: '' })
    setResultado(null)
    setErro(null)
    inputNomeRef.current?.focus()
  }

  const abrir = async (id: number) => {
    if (dirty && !confirm('Há alterações não salvas. Descartar e abrir outra?')) return
    try {
      const q: QuerySalvaDetalhe = await abrirQuerySalva(id)
      setSql(q.sql_texto)
      setNome(q.nome)
      setDescricao(q.descricao || '')
      setQueryAtualId(q.id)
      setBaseline({ sql: q.sql_texto, nome: q.nome, descricao: q.descricao || '' })
      setResultado(null)
      setErro(null)
    } catch (e) {
      toast({
        title: 'Falha ao abrir',
        description: mensagemErro(e, 'Tente novamente.'),
        variant: 'destructive',
      })
    }
  }

  const salvar = async () => {
    if (!nome.trim()) {
      setErro('Dê um nome à query antes de salvar.')
      inputNomeRef.current?.focus()
      return
    }
    if (!sql.trim()) {
      setErro('Não dá pra salvar uma query vazia.')
      return
    }
    setErro(null)
    setSalvando(true)
    try {
      const payload = {
        nome: nome.trim(),
        descricao: descricao.trim() || null,
        sql_texto: sql,
        parametros_json: { limite_preview: LIMITE_PREVIEW_DEFAULT },
      }
      const salva = queryAtualId != null
        ? await atualizarQuerySalva(queryAtualId, payload)
        : await criarQuerySalva(payload)
      setQueryAtualId(salva.id)
      setBaseline({ sql: salva.sql_texto, nome: salva.nome, descricao: salva.descricao || '' })
      await recarregarBiblioteca()
      toast({
        title: queryAtualId != null ? 'Query atualizada' : 'Query salva',
        description: `"${salva.nome}" guardada na sua biblioteca.`,
        variant: 'success',
      })
    } catch (e) {
      const msg = mensagemErro(e, 'Falha ao salvar.')
      setErro(msg)
      toast({ title: 'Não foi possível salvar', description: msg, variant: 'destructive' })
    } finally {
      setSalvando(false)
    }
  }

  const excluir = async (q: QuerySalvaResumo) => {
    if (!confirm(`Excluir a query "${q.nome}"? Isso não pode ser desfeito.`)) return
    try {
      await excluirQuerySalva(q.id)
      if (q.id === queryAtualId) {
        // Se apagou a aberta, limpa pra "nova"
        setSql('')
        setNome('')
        setDescricao('')
        setQueryAtualId(null)
        setBaseline({ sql: '', nome: '', descricao: '' })
      }
      await recarregarBiblioteca()
      toast({ title: 'Query excluída', variant: 'success' })
    } catch (e) {
      toast({
        title: 'Falha ao excluir',
        description: mensagemErro(e, 'Tente novamente.'),
        variant: 'destructive',
      })
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 md:px-6 py-6 md:py-8">
      <button
        onClick={() => navigate('/menu')}
        className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground mb-6"
      >
        <ChevronLeft className="h-4 w-4" />
        <span>Menu</span>
      </button>

      <div className="mb-5">
        <div className="flex items-center gap-3 mb-2">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <TerminalSquare className="h-5 w-5" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight">Código SQL</h1>
        </div>
        <p className="text-sm text-muted-foreground">
          Consulte diretamente o Oracle Protheus. Apenas <code className="font-mono text-xs bg-muted px-1 py-0.5 rounded">SELECT</code> e <code className="font-mono text-xs bg-muted px-1 py-0.5 rounded">WITH</code> são permitidos. Timeout de 4 minutos.
        </p>
      </div>

      <div className="mb-4 flex items-start gap-3 rounded-lg border border-primary/30 bg-primary/5 p-3 text-sm">
        <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-primary" />
        <p className="text-foreground">
          Toda consulta executada é <strong>registrada nos logs de acesso</strong> com o texto completo do SQL e duração.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-[260px_1fr] gap-4">
        {/* ============ Sidebar: minhas queries ============ */}
        <aside className="md:sticky md:top-4 md:self-start">
          <Card className="p-0 overflow-hidden">
            <div className="flex items-center justify-between px-3 py-2 border-b border-border bg-muted">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <FileCode2 className="h-4 w-4 text-primary" />
                Minhas queries
              </div>
              <Button size="sm" variant="ghost" onClick={novaQuery} title="Nova query">
                <Plus className="h-4 w-4" />
              </Button>
            </div>
            <div className="max-h-[70vh] overflow-y-auto">
              {carregandoBiblioteca ? (
                <div className="p-4 text-xs text-muted-foreground">Carregando…</div>
              ) : biblioteca.length === 0 ? (
                <div className="p-4 text-xs text-muted-foreground">
                  Você ainda não salvou nenhuma query.
                </div>
              ) : (
                <ul className="divide-y divide-border">
                  {biblioteca.map((q) => {
                    const ativa = q.id === queryAtualId
                    return (
                      <li
                        key={q.id}
                        className={cn(
                          'group flex items-start gap-2 px-3 py-2 text-sm hover:bg-muted/50 cursor-pointer',
                          ativa && 'bg-primary/5 border-l-2 border-l-primary',
                        )}
                        onClick={() => abrir(q.id)}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="font-medium truncate">{q.nome}</div>
                          {q.descricao && (
                            <div className="text-xs text-muted-foreground truncate">
                              {q.descricao}
                            </div>
                          )}
                        </div>
                        <button
                          onClick={(e) => { e.stopPropagation(); excluir(q) }}
                          className="opacity-0 group-hover:opacity-100 shrink-0 p-1 rounded hover:bg-destructive/10 text-muted-foreground hover:text-destructive"
                          title="Excluir"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>
          </Card>
        </aside>

        {/* ============ Editor + resultado ============ */}
        <div>
          {/* Nome + descrição */}
          <Card className="p-3 mb-3 space-y-2">
            <div className="flex items-center gap-2">
              <input
                ref={inputNomeRef}
                value={nome}
                onChange={(e) => setNome(e.target.value)}
                placeholder="Nome da query (obrigatório pra salvar)"
                className="flex-1 bg-transparent border-b border-border focus:border-primary outline-none px-1 py-1 text-sm"
                disabled={salvando}
              />
              {queryAtualId != null && (
                <span className="text-xs text-muted-foreground">
                  #{queryAtualId}{dirty && ' · *'}
                </span>
              )}
            </div>
            <input
              value={descricao}
              onChange={(e) => setDescricao(e.target.value)}
              placeholder="Descrição (opcional)"
              className="w-full bg-transparent border-b border-border focus:border-primary outline-none px-1 py-1 text-xs text-muted-foreground"
              disabled={salvando}
            />
          </Card>

          {/* Editor */}
          <Card className="p-0 overflow-hidden mb-3">
            <div className="flex items-center justify-between px-3 py-1.5 border-b border-border bg-muted text-xs text-muted-foreground">
              <span className="font-mono">sql · Ctrl+Enter executa</span>
              <span>{sql.length}/50000</span>
            </div>
            <SqlEditor
              value={sql}
              onChange={setSql}
              onRun={executar}
              disabled={executando || baixando}
              placeholder={`SELECT a1_cod, a1_nome\nFROM sa1010\nWHERE rownum <= 100\n  AND a1_nome LIKE '%KLABIN%'`}
              height="340px"
            />
          </Card>

          {/* Botões */}
          <div className="flex flex-wrap gap-2 mb-5">
            <Button onClick={executar} disabled={executando || baixando}>
              <Play className="h-4 w-4" />
              {executando ? 'Executando…' : 'Executar (preview)'}
            </Button>
            <Button variant="outline" onClick={baixar} disabled={executando || baixando}>
              <Download className="h-4 w-4" />
              {baixando ? 'Enviando…' : 'Baixar CSV completo'}
            </Button>
            <Button variant="outline" onClick={formatar} disabled={executando || baixando || !sql.trim()}>
              <Sparkles className="h-4 w-4" />
              Formatar
            </Button>
            <Button
              variant={dirty ? 'default' : 'outline'}
              onClick={salvar}
              disabled={salvando || !sql.trim() || !nome.trim()}
            >
              <Save className="h-4 w-4" />
              {salvando ? 'Salvando…' : (queryAtualId != null ? 'Atualizar' : 'Salvar')}
            </Button>
          </div>

          {/* Erro */}
          {erro && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive"
            >
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <span className="font-mono text-xs break-all">{erro}</span>
            </div>
          )}

          {/* Resultado */}
          {resultado && (
            <section>
              <div className="flex items-center justify-between mb-3 text-sm">
                <div className="text-muted-foreground">
                  <span className="font-semibold text-foreground">{resultado.total}</span> linha(s) ·{' '}
                  <span className="font-semibold text-foreground">
                    {(resultado.duracao_ms / 1000).toFixed(1)}s
                  </span>
                  {resultado.truncado && (
                    <span className="ml-2 text-primary">
                      · preview truncado — use "Baixar CSV completo" para ver tudo
                    </span>
                  )}
                </div>
              </div>

              <Card className="overflow-hidden">
                <div className="overflow-auto max-h-[600px]">
                  <table className="w-full text-xs">
                    <thead className="bg-muted sticky top-0">
                      <tr>
                        {resultado.colunas.map((c) => (
                          <th
                            key={c}
                            className="px-3 py-2 text-left font-semibold text-muted-foreground uppercase tracking-wider border-b border-border whitespace-nowrap"
                          >
                            {c}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {resultado.linhas.length === 0 && (
                        <tr>
                          <td
                            colSpan={Math.max(1, resultado.colunas.length)}
                            className="px-3 py-6 text-center text-muted-foreground"
                          >
                            Nenhum registro.
                          </td>
                        </tr>
                      )}
                      {resultado.linhas.map((linha, i) => (
                        <tr
                          key={i}
                          className={cn(
                            'border-b border-border last:border-0',
                            i % 2 === 1 && 'bg-muted/30',
                          )}
                        >
                          {linha.map((valor, j) => (
                            <td
                              key={j}
                              className="px-3 py-1.5 font-mono whitespace-nowrap max-w-[400px] overflow-hidden text-ellipsis"
                              title={valor == null ? '' : String(valor)}
                            >
                              {valor == null ? (
                                <span className="opacity-40 italic">null</span>
                              ) : (
                                String(valor)
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            </section>
          )}
        </div>
      </div>
    </div>
  )
}
