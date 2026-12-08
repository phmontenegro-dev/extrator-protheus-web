import { useMemo } from 'react'
import CodeMirror from '@uiw/react-codemirror'
import { sql, PostgreSQL } from '@codemirror/lang-sql'
import { keymap, EditorView } from '@codemirror/view'
import { Prec } from '@codemirror/state'
import { technocoatTheme } from './sqlEditorTheme'

/**
 * Editor SQL baseado em CodeMirror 6.
 *
 * Recursos:
 *   - Syntax highlight de SQL (dialeto PostgreSQL por default — cobre bem
 *     também o Oracle, que é o alvo real do backend)
 *   - Ctrl+Enter / Cmd+Enter dispara `onRun`
 *   - Line numbers, bracket matching, word wrap configurável
 *   - Tema Technocoat (fundo black olive + verde Technocoat pros keywords),
 *     sempre escuro, mesmo no light mode do app. Combina com o resto da
 *     UI em vez do cinza-azulado genérico do one-dark.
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
      // NÃO passar oneDark aqui — ele é passado como prop `theme`
      // separada abaixo. Quando passamos como extension, o
      // @uiw/react-codemirror ainda aplica o tema light default por cima,
      // e o resultado é só gutter escuro com fundo claro.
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
        theme={technocoatTheme}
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
