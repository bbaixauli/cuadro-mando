import { Loader } from '@mantine/core'
import { lazy, Suspense } from 'react'

// El editor de consultas lleva CodeMirror (~150 kB comprimido): se carga solo al abrirlo.
const QueryEditor = lazy(() =>
  import('../pages/queries/QueryEditorPage').then((m) => ({ default: m.QueryEditorPage })),
)

export function LazyQueryEditorPage() {
  return (
    <Suspense fallback={<Loader m="md" />}>
      <QueryEditor />
    </Suspense>
  )
}
