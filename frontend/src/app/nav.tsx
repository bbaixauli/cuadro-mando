import { IconHome } from '@tabler/icons-react'
import type { ReactNode } from 'react'

export interface NavItem {
  /** Clave de traducción del texto. */
  label: 'nav.home'
  to: string
  icon: ReactNode
}

/** Entradas del menú lateral. Se irán añadiendo con cada funcionalidad. */
export const navItems: NavItem[] = [{ label: 'nav.home', to: '/', icon: <IconHome size={18} /> }]
