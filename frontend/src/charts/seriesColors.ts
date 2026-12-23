import { createContext, useContext } from 'react'
import { SeriesColors } from './palette'

export const SeriesColorsContext = createContext<SeriesColors | null>(null)

const fallback = new SeriesColors()

/** Colores de serie del cuadro de mando (o unos propios fuera de él). */
export function useSeriesColors(): SeriesColors {
  return useContext(SeriesColorsContext) ?? fallback
}
