import type { RouteObject } from 'react-router'
import { RouteError } from '../components/RouteError'
import { ChangePasswordPage } from '../pages/ChangePasswordPage'
import { HomePage } from '../pages/HomePage'
import { LoginPage } from '../pages/LoginPage'
import { NotFoundPage } from '../pages/NotFoundPage'
import { TokensPage } from '../pages/TokensPage'
import { ExportsPage } from '../pages/exports/ExportsPage'
import { AppearancePage } from '../pages/admin/AppearancePage'
import { SettingsPage } from '../pages/admin/SettingsPage'
import { AuditPage } from '../pages/admin/AuditPage'
import { SystemStatusPage } from '../pages/admin/SystemStatusPage'
import { ConnectionsPage } from '../pages/admin/ConnectionsPage'
import { RolesPage } from '../pages/admin/RolesPage'
import { UsersPage } from '../pages/admin/UsersPage'
import { QueriesPage } from '../pages/queries/QueriesPage'
import { DashboardsPage } from '../pages/dashboards/DashboardsPage'
import { CombinedEditorPage } from '../pages/combined/CombinedEditorPage'
import { CombinedPage } from '../pages/combined/CombinedPage'
import { TableDetailPage } from '../pages/tables/TableDetailPage'
import { TablesPage } from '../pages/tables/TablesPage'
import { AppLayout } from './AppLayout'
import { LazyDashboardEditorPage, LazyDashboardPage, LazyQueryEditorPage } from './lazyPages'
import { RequireAuth } from './RequireAuth'

export const routes: RouteObject[] = [
  { path: '/login', element: <LoginPage />, errorElement: <RouteError /> },
  {
    path: '/cambiar-password',
    errorElement: <RouteError />,
    element: (
      <RequireAuth allowPendingPassword>
        <ChangePasswordPage />
      </RequireAuth>
    ),
  },
  {
    element: (
      <RequireAuth>
        <AppLayout />
      </RequireAuth>
    ),
    errorElement: <RouteError />,
    children: [
      { index: true, element: <HomePage /> },
      { path: 'tokens', element: <TokensPage /> },
      { path: 'exportaciones', element: <ExportsPage /> },
      { path: 'consultas', element: <QueriesPage /> },
      {
        path: 'consultas/nueva',
        element: (
          <RequireAuth permission="queries.create">
            <LazyQueryEditorPage />
          </RequireAuth>
        ),
      },
      {
        path: 'consultas/:id',
        element: <LazyQueryEditorPage />,
      },
      { path: 'cuadros', element: <DashboardsPage /> },
      { path: 'cuadros/:id', element: <LazyDashboardPage /> },
      { path: 'cuadros/:id/editar', element: <LazyDashboardEditorPage /> },
      { path: 'tablas', element: <TablesPage /> },
      { path: 'tablas/:id', element: <TableDetailPage /> },
      { path: 'combinados', element: <CombinedPage /> },
      {
        path: 'combinados/nuevo',
        element: (
          <RequireAuth permission="queries.create">
            <CombinedEditorPage />
          </RequireAuth>
        ),
      },
      { path: 'combinados/:id', element: <CombinedEditorPage /> },
      {
        path: 'admin/usuarios',
        element: (
          <RequireAuth permission="users.manage">
            <UsersPage />
          </RequireAuth>
        ),
      },
      {
        path: 'admin/roles',
        element: (
          <RequireAuth permission="roles.manage">
            <RolesPage />
          </RequireAuth>
        ),
      },
      {
        path: 'admin/conexiones',
        element: (
          <RequireAuth permission="connections.manage">
            <ConnectionsPage />
          </RequireAuth>
        ),
      },
      {
        path: 'admin/auditoria',
        element: (
          <RequireAuth permission="audit.view">
            <AuditPage />
          </RequireAuth>
        ),
      },
      {
        path: 'admin/estado',
        element: (
          <RequireAuth permission="connections.manage">
            <SystemStatusPage />
          </RequireAuth>
        ),
      },
      {
        path: 'admin/apariencia',
        element: (
          <RequireAuth permission="appearance.manage">
            <AppearancePage />
          </RequireAuth>
        ),
      },
      {
        path: 'admin/configuracion',
        element: (
          <RequireAuth permission="settings.manage">
            <SettingsPage />
          </RequireAuth>
        ),
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]
