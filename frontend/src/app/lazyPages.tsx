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

// Los cuadros de mando llevan ECharts: también bajo demanda.
const Dashboard = lazy(() =>
  import('../pages/dashboards/DashboardPage').then((m) => ({ default: m.DashboardPage })),
)

const DashboardEditor = lazy(() =>
  import('../pages/dashboards/editor/DashboardEditorPage').then((m) => ({
    default: m.DashboardEditorPage,
  })),
)

export function LazyDashboardEditorPage() {
  return (
    <Suspense fallback={<Loader m="md" />}>
      <DashboardEditor />
    </Suspense>
  )
}

export function LazyDashboardPage() {
  return (
    <Suspense fallback={<Loader m="md" />}>
      <Dashboard />
    </Suspense>
  )
}
