import { DEFAULT_THEME } from '@mantine/core'
import { describe, expect, it } from 'vitest'
import { contrastRatio, readableOn, textOnFill } from './contrast'

describe('contraste', () => {
  it('calcula la razón de WCAG', () => {
    expect(contrastRatio('#ffffff', '#000000')).toBeCloseTo(21, 1)
    expect(contrastRatio('#868e96', '#ffffff')).toBeCloseTo(3.32, 2)
  })

  it('ajusta un color hasta que se lee sobre el fondo', () => {
    const green = DEFAULT_THEME.colors.green
    const fixed = readableOn(green[9], green[1])
    expect(contrastRatio(fixed, green[1])).toBeGreaterThanOrEqual(4.5)
    expect(readableOn('#000000', '#ffffff')).toBe('#000000')
    expect(contrastRatio(readableOn('#e03131', '#242424'), '#242424')).toBeGreaterThanOrEqual(4.5)
  })

  it('elige blanco o negro sobre cualquier relleno de la paleta', () => {
    for (const shades of Object.values(DEFAULT_THEME.colors)) {
      for (const fill of shades)
        expect(contrastRatio(textOnFill(fill), fill)).toBeGreaterThanOrEqual(4.5)
    }
  })
})
