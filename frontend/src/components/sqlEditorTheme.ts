/**
 * Tema CodeMirror 6 customizado — paleta Technocoat.
 *
 * Usa as mesmas cores que o resto do app (verde #3cd070 + black olive
 * #3b3c36 do dark mode definido em index.css), em vez do one-dark genérico.
 *
 * Mantém escuro MESMO no light mode do app — o editor sempre tem fundo
 * escuro pra texto claro ser legível e combinar com o header verde.
 */
import { EditorView } from '@codemirror/view'
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { tags as t } from '@lezer/highlight'
import { Extension } from '@codemirror/state'


// ---- Paleta (espelha index.css do app) ----
const BG       = '#3b3c36'   // surface (black olive) — fundo da área de texto
const GUTTER   = '#2f302b'   // um tom mais escuro que BG — barra de números
const FG       = '#f2f2f2'   // texto normal (quase branco)
const MUTED    = '#9ca29a'   // texto secundário (comentários, números de linha inativos)
const BORDER   = '#4d4e48'   // divisórias internas
const SELECTION = '#1f4d2c'  // verde escuro pra background de seleção
const ACTIVE   = 'rgba(60, 208, 112, 0.10)'   // fundo da linha ativa (verde 10%)
const CARET    = '#3cd070'   // cursor verde Technocoat

// Cores de highlight
const KEYWORD    = '#3cd070'   // verde Technocoat (SELECT, FROM, WHERE)
const STRING     = '#e5c07b'   // amarelo suave
const NUMBER     = '#56b6c2'   // azul-ciano
const COMMENT    = '#7f8278'   // cinza-oliva, em itálico
const OPERATOR   = '#f2f2f2'   // branco — operadores viram "neutros"
const FUNCTION_NAME = '#a9e6c3'   // verde-claro — funções (NVL, COUNT, etc.)
const PUNCTUATION = '#c5c7c0'   // cinza-claro pra vírgulas/parênteses
const TYPE       = '#c678dd'   // roxo pra tipos
const VARIABLE   = '#f2f2f2'   // nomes de coluna/tabela em branco


// Tema visual (cores de fundo, cursor, seleção, gutter)
const technocoatEditorTheme = EditorView.theme(
  {
    '&': {
      color: FG,
      backgroundColor: BG,
    },
    '.cm-content': {
      caretColor: CARET,
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
    },
    '.cm-cursor, .cm-dropCursor': {
      borderLeftColor: CARET,
    },
    '&.cm-focused .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection': {
      backgroundColor: SELECTION,
    },
    '.cm-panels': { backgroundColor: GUTTER, color: FG },
    '.cm-panels.cm-panels-top': { borderBottom: `1px solid ${BORDER}` },
    '.cm-panels.cm-panels-bottom': { borderTop: `1px solid ${BORDER}` },
    '.cm-searchMatch': {
      backgroundColor: 'rgba(60, 208, 112, 0.35)',
      outline: `1px solid ${KEYWORD}`,
    },
    '.cm-searchMatch.cm-searchMatch-selected': {
      backgroundColor: 'rgba(60, 208, 112, 0.55)',
    },
    '.cm-activeLine': { backgroundColor: ACTIVE },
    '.cm-selectionMatch': { backgroundColor: 'rgba(60, 208, 112, 0.18)' },
    '.cm-matchingBracket, .cm-nonmatchingBracket': {
      backgroundColor: 'rgba(60, 208, 112, 0.25)',
      outline: `1px solid ${KEYWORD}`,
    },
    '.cm-gutters': {
      backgroundColor: GUTTER,
      color: MUTED,
      border: 'none',
      borderRight: `1px solid ${BORDER}`,
    },
    '.cm-activeLineGutter': {
      backgroundColor: 'rgba(60, 208, 112, 0.10)',
      color: KEYWORD,
    },
    '.cm-foldPlaceholder': {
      backgroundColor: BORDER,
      border: 'none',
      color: FG,
    },
    '.cm-tooltip': {
      border: `1px solid ${BORDER}`,
      backgroundColor: GUTTER,
      color: FG,
    },
    '.cm-tooltip.cm-tooltip-autocomplete > ul > li[aria-selected]': {
      backgroundColor: 'rgba(60, 208, 112, 0.18)',
      color: FG,
    },
    '.cm-placeholder': {
      color: MUTED,
      fontStyle: 'italic',
    },
  },
  { dark: true },
)


// Highlight (cores por token)
const technocoatHighlightStyle = HighlightStyle.define([
  { tag: [t.keyword, t.operatorKeyword, t.modifier, t.controlKeyword],
    color: KEYWORD, fontWeight: '600' },

  { tag: [t.string, t.special(t.string)], color: STRING },
  { tag: [t.number, t.bool, t.null], color: NUMBER },

  { tag: [t.comment, t.lineComment, t.blockComment],
    color: COMMENT, fontStyle: 'italic' },

  { tag: [t.function(t.variableName), t.function(t.propertyName)],
    color: FUNCTION_NAME },

  { tag: [t.punctuation, t.separator, t.bracket, t.paren],
    color: PUNCTUATION },

  { tag: [t.operator, t.derefOperator, t.logicOperator, t.arithmeticOperator,
          t.compareOperator, t.updateOperator],
    color: OPERATOR },

  { tag: [t.typeName, t.className], color: TYPE },

  { tag: [t.variableName, t.propertyName, t.attributeName],
    color: VARIABLE },

  { tag: t.invalid, color: '#ff6b6b' },
])


export const technocoatTheme: Extension = [
  technocoatEditorTheme,
  syntaxHighlighting(technocoatHighlightStyle),
]
