import { darken, lighten, luminance } from '@mantine/core'

/** Contraste WCAG 2.1 entre dos colores (1 a 21). */
export function contrastRatio(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number]
  return (hi + 0.05) / (lo + 0.05)
}

/**
 * El color más parecido a `color` que alcanza `min` sobre `background`: lo oscurece (fondo claro)
 * o lo aclara (fondo oscuro) en pasos pequeños.
 */
export function readableOn(color: string, background: string, min = 4.5): string {
  const towardsDark = luminance(background) > 0.18
  let result = color
  for (let step = 1; contrastRatio(result, background) < min && step <= 20; step++) {
    result = towardsDark ? darken(color, step * 0.05) : lighten(color, step * 0.05)
  }
  return result
}

/** Texto blanco o negro sobre un relleno: con el umbral de 0,18 ambos dan ≥ 4,5:1. */
export function textOnFill(fill: string): string {
  return luminance(fill) > 0.18 ? '#000000' : '#ffffff'
}
