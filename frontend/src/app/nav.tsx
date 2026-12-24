import {
  IconArrowsJoin,
  IconChartBar,
  IconDatabase,
  IconFileDatabase,
  IconHistory,
  IconHeartbeat,
  IconHome,
  IconPalette,
  IconSettings,
  IconShieldLock,
  IconTable,
  IconUsers,
} from '@tabler/icons-react'
import type { ReactNode } from 'react'
import type { Permission } from '../api/auth'

export interface NavItem {
  /** Clave de traducción del texto. */
  label:
    | 'nav.home'
    | 'nav.dashboards'
    | 'nav.queries'
    | 'nav.tables'
    | 'nav.combined'
    | 'nav.users'
    | 'nav.roles'
    | 'nav.connections'
    | 'nav.audit'
    | 'nav.system'
    | 'nav.appearance'
    | 'nav.settings'
  to: string
  icon: ReactNode
  /** Permiso global necesario para ver la entrada. */
  permission?: Permission
}

/** Entradas del menú lateral. Se irán añadiendo con cada funcionalidad. */
export const navItems: NavItem[] = [
  { label: 'nav.home', to: '/', icon: <IconHome size={18} /> },
  { label: 'nav.dashboards', to: '/cuadros', icon: <IconChartBar size={18} /> },
  { label: 'nav.queries', to: '/consultas', icon: <IconFileDatabase size={18} /> },
  { label: 'nav.tables', to: '/tablas', icon: <IconTable size={18} /> },
  { label: 'nav.combined', to: '/combinados', icon: <IconArrowsJoin size={18} /> },
  {
    label: 'nav.users',
    to: '/admin/usuarios',
    icon: <IconUsers size={18} />,
    permission: 'users.manage',
  },
  {
    label: 'nav.roles',
    to: '/admin/roles',
    icon: <IconShieldLock size={18} />,
    permission: 'roles.manage',
  },
  {
    label: 'nav.connections',
    to: '/admin/conexiones',
    icon: <IconDatabase size={18} />,
    permission: 'connections.manage',
  },
  {
    label: 'nav.audit',
    to: '/admin/auditoria',
    icon: <IconHistory size={18} />,
    permission: 'audit.view',
  },
  {
    label: 'nav.system',
    to: '/admin/estado',
    icon: <IconHeartbeat size={18} />,
    permission: 'connections.manage',
  },
  {
    label: 'nav.appearance',
    to: '/admin/apariencia',
    icon: <IconPalette size={18} />,
    permission: 'appearance.manage',
  },
  {
    label: 'nav.settings',
    to: '/admin/configuracion',
    icon: <IconSettings size={18} />,
    permission: 'settings.manage',
  },
]
