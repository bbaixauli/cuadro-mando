import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { oneDarkTheme } from '@codemirror/theme-one-dark'
import { tags as t } from '@lezer/highlight'

/**
 * Tema oscuro del editor: el de One Dark con los colores del resaltado ajustados a 4,5:1 sobre
 * su fondo (#2B313D con la línea activa). El original deja las palabras clave en 4,43:1, los
 * nombres en 4,08:1 y los comentarios en 3,6:1.
 */
const violet = '#d7a4f5' // 6,54:1
const coral = '#f0a0a6' // 6,39:1
const blue = '#61afef' // 5,52:1
const orange = '#e0b088' // 6,67:1
const yellow = '#e5c07b' // 7,55:1
const cyan = '#56b6c2' // 5,51:1
const gray = '#9da5b4' // 5,27:1
const green = '#98c379' // 6,47:1
const ivory = '#abb2bf' // 6,12:1

const highlight = HighlightStyle.define([
  { tag: t.keyword, color: violet },
  { tag: [t.name, t.deleted, t.character, t.propertyName, t.macroName], color: coral },
  { tag: [t.function(t.variableName), t.labelName], color: blue },
  { tag: [t.color, t.constant(t.name), t.standard(t.name)], color: orange },
  { tag: [t.definition(t.name), t.separator], color: ivory },
  {
    tag: [t.typeName, t.className, t.number, t.changed, t.annotation, t.modifier, t.self],
    color: yellow,
  },
  {
    tag: [t.operator, t.operatorKeyword, t.url, t.escape, t.regexp, t.special(t.string)],
    color: cyan,
  },
  { tag: [t.meta, t.comment], color: gray },
  { tag: t.strong, fontWeight: 'bold' },
  { tag: t.emphasis, fontStyle: 'italic' },
  { tag: t.link, color: gray, textDecoration: 'underline' },
  { tag: [t.atom, t.bool, t.special(t.variableName)], color: orange },
  { tag: [t.processingInstruction, t.string, t.inserted], color: green },
  { tag: t.invalid, color: '#ffffff' },
])

export const darkEditorTheme = [oneDarkTheme, syntaxHighlighting(highlight)]
