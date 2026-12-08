import { useMemo } from 'react'
import CodeMirror from '@uiw/react-codemirror'
import { sql, PostgreSQL } from '@codemirror/lang-sql'
import { keymap, EditorView } from '@codemirror/view'
import { Prec } from '@codemirror/state'
import { oneDark } from '@codemirror/theme-one-dark'

/**
 * Editor SQL baseado em CodeMirror 6.
 *
 * Recursos:
 *   - Syntax highlight de SQL (dialeto PostgreSQL por default — cobre bem
 *     também o Oracle, que é o alvo real do backend)
 *   - Ctrl+Enter / Cmd+Enter dispara `onRun`
 *   - Line numbers, bracket matching, word wrap configurável
 *   - Tema one-dark SEMPRE, mesmo no light mode do app — o default do
 *     CodeMirror é fundo claro com cores de highlight projetadas pra fundo
 *     claro, mas aqui a paleta do app usa texto branco/claro que fica
 *     ilegível em fundo claro. Fixar escuro resolve isso.
 *
 * Preparação pra futuro: pra ligar autocomplete de tabelas Protheus, basta
 * expor o `schema` do dialeto SQL — vem pronto do pacote, só precisa de um
 * dict `{tabela: [colunas]}` servido pelo backend.
 */
export type SqlEditorProps = {
  value: string
  onChange: (v: string) => void
  onRun?: () => void
  placeholder?: string
  disabled?: boolean
  height?: string | number
  className?: string
}

export default function SqlEditor({
  value,
  onChange,
  onRun,
  placeholder = 'SELECT ...',
  disabled = false,
  height = '400px',
  className,
}: SqlEditorProps) {
  const extensions = useMemo(() => {
    const exts = [
      sql({ dialect: PostgreSQL, upperCaseKeywords: true }),
      EditorView.lineWrapping,
      oneDark,   // Tema escuro fixo — ver comentário no topo do arquivo.
    ]
    if (onRun) {
      // Prec.highest pra Ctrl+Enter não ser engolido por outros bindings
      // (ex: o default de "Cmd-Enter: inserir linha").
      exts.push(
        Prec.highest(
          keymap.of([
            {
              key: 'Mod-Enter',    // Mod = Cmd no mac, Ctrl no resto
              run: () => {
                onRun()
                return true
              },
            },
          ]),
        ),
      )
    }
    return exts
  }, [onRun])

  return (
    <div className={className}>
      <CodeMirror
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        height={typeof height === 'number' ? `${height}px` : height}
        editable={!disabled}
        readOnly={disabled}
        extensions={extensions}
        basicSetup={{
          lineNumbers: true,
          highlightActiveLine: true,
          highlightActiveLineGutter: true,
          bracketMatching: true,
          closeBrackets: true,
          autocompletion: true,
          foldGutter: true,
          indentOnInput: true,
        }}
      />
    </div>
  )
}
