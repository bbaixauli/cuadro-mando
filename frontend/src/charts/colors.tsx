import { type ReactNode, useState } from 'react'
import { SeriesColors } from './palette'
import { SeriesColorsContext } from './seriesColors'

/**
 * Colores de serie compartidos por los componentes de un cuadro de mando: la misma serie lleva el
 * mismo color en todos ellos y lo conserva al cambiar los filtros.
 */
export function SeriesColorsProvider({ children }: { children: ReactNode }) {
  const [colors] = useState(() => new SeriesColors())
  return <SeriesColorsContext value={colors}>{children}</SeriesColorsContext>
}
