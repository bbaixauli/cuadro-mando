/**
 * Paleta de los gráficos. Las ocho posiciones categóricas se asignan en orden fijo (el orden es
 * lo que garantiza que se distingan con daltonismo) y cada modo tiene sus propios tonos, no una
 * inversión automática. Validada con el validador de paletas: contraste y separación entre
 * posiciones adyacentes en claro (#ffffff) y oscuro (#242424, fondo de las tarjetas de Mantine).
 */

export type Scheme = 'light' | 'dark'

export const CATEGORICAL: Record<Scheme, readonly string[]> = {
  light: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'],
  dark: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'],
}

/** Máximo de series con color propio; el resto se agrupa en «Otros». */
export const MAX_SERIES = CATEGORICAL.light.length

/** Gris para «Otros» (no es una posición categórica). */
export const OTHER_COLOR: Record<Scheme, string> = { light: '#a3a3a3', dark: '#6b6b6b' }

export interface Chrome {
  surface: string
  text: string
  textSecondary: string
  grid: string
  axis: string
  good: string
  bad: string
}

export const CHROME: Record<Scheme, Chrome> = {
  light: {
    surface: '#ffffff',
    text: '#191919',
    textSecondary: '#666666',
    grid: '#e7e7e7',
    axis: '#c2c2c2',
    good: '#006c10',
    bad: '#dc3c3d',
  },
  dark: {
    surface: '#242424', // fondo de las tarjetas en modo oscuro (dark-7 de Mantine)
    text: '#efefef',
    textSecondary: '#9c9c9c',
    grid: '#383838',
    axis: '#4f4f4f',
    good: '#53c556',
    bad: '#eb6263',
  },
}

/** Lee una variable CSS del tema (las pone la apariencia configurada); vacía fuera del navegador. */
function themeVariable(name: string): string {
  if (typeof document === 'undefined') return ''
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

/**
 * Colores de texto, fondo y estado de los gráficos según la apariencia configurada (variables del
 * tema), con los de `CHROME` si no están. La rejilla y los ejes no se configuran.
 */
export function chromeFor(scheme: Scheme): Chrome {
  const base = CHROME[scheme]
  return {
    ...base,
    surface: themeVariable('--mantine-color-body') || base.surface,
    text: themeVariable('--mantine-color-text') || base.text,
    textSecondary: themeVariable('--mantine-color-dimmed') || base.textSecondary,
    good: themeVariable('--mantine-color-green-text') || base.good,
    bad: themeVariable('--mantine-color-red-text') || base.bad,
  }
}

/** Fuente de los gráficos: la del tema. */
export function chartFont(): string {
  return (
    themeVariable('--mantine-font-family') ||
    'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
  )
}

/**
 * Asigna a cada serie (por su nombre) una posición de la paleta la primera vez que aparece y la
 * conserva: al filtrar, las series que quedan no cambian de color.
 */
export class SeriesColors {
  private readonly slots = new Map<string, number>()

  slot(name: string): number {
    let slot = this.slots.get(name)
    if (slot === undefined) {
      slot = this.slots.size % MAX_SERIES
      this.slots.set(name, slot)
    }
    return slot
  }

  color(name: string, scheme: Scheme, other = false): string {
    return other
      ? OTHER_COLOR[scheme]
      : (CATEGORICAL[scheme][this.slot(name)] ?? OTHER_COLOR[scheme])
  }
}
