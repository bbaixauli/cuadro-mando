import { MySQL, PLSQL, PostgreSQL, sql } from '@codemirror/lang-sql'
import { EditorView } from '@codemirror/view'
import { useComputedColorScheme } from '@mantine/core'
import CodeMirror, { type ReactCodeMirrorRef } from '@uiw/react-codemirror'
import { type Ref, useImperativeHandle, useMemo, useRef } from 'react'
import type { ServerEngine } from '../api/connections'
import { darkEditorTheme } from './editorTheme'

const DIALECTS = { postgresql: PostgreSQL, oracle: PLSQL, mysql: MySQL }

export interface SqlEditorHandle {
  /** Inserta texto en el cursor (o sustituye la selección). */
  insert: (text: string) => void
}

interface Props {
  value: string
  onChange: (value: string) => void
  engine?: ServerEngine
  readOnly?: boolean
  height?: string
  label: string
  ref?: Ref<SqlEditorHandle>
}

/**
 * Editor SQL (CodeMirror 6) con resaltado según el dialecto del motor. Se empaqueta con la
 * aplicación: no descarga nada de una CDN, así funciona tras un proxy o sin Internet.
 */
export function SqlEditor({
  value,
  onChange,
  engine,
  readOnly = false,
  height = '320px',
  label,
  ref,
}: Props) {
  const editor = useRef<ReactCodeMirrorRef>(null)
  const scheme = useComputedColorScheme('light')
  const extensions = useMemo(
    () => [
      // Una fuente REST no lleva SQL sino la petición en JSON: sin resaltado de SQL.
      ...(engine === 'rest'
        ? []
        : [sql({ dialect: engine ? DIALECTS[engine] : undefined, upperCaseKeywords: true })]),
      EditorView.lineWrapping,
      EditorView.contentAttributes.of({ 'aria-label': label }),
    ],
    [engine, label],
  )

  useImperativeHandle(ref, () => ({
    insert: (text: string) => {
      const view = editor.current?.view
      if (!view) return
      view.dispatch(view.state.replaceSelection(text))
      view.focus()
    },
  }))

  return (
    <CodeMirror
      ref={editor}
      value={value}
      onChange={onChange}
      extensions={extensions}
      readOnly={readOnly}
      editable={!readOnly}
      height={height}
      theme={scheme === 'dark' ? darkEditorTheme : 'light'}
      basicSetup={{ foldGutter: false, highlightActiveLine: !readOnly }}
      style={{ border: '1px solid var(--mantine-color-default-border)', borderRadius: 4 }}
    />
  )
}
