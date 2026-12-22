import { IconHome, IconUsers } from '@tabler/icons-react'
import type { ReactNode } from 'react'

export interface NavItem {
  /** Clave de traducción del texto. */
  label: 'nav.home' | 'nav.users'
  to: string
  icon: ReactNode
  /** Solo visible para superusuarios. */
  superuser?: boolean
}

/** Entradas del menú lateral. Se irán añadiendo con cada funcionalidad. */
export const navItems: NavItem[] = [
  { label: 'nav.home', to: '/', icon: <IconHome size={18} /> },
  { label: 'nav.users', to: '/admin/usuarios', icon: <IconUsers size={18} />, superuser: true },
]
