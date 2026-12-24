import { createTheme, DEFAULT_THEME, mergeMantineTheme, rem } from '@mantine/core'
import { describe, expect, it } from 'vitest'
import { DEFAULT_APPEARANCE } from '../api/appearance'
import { contrastRatio } from './contrast'
import { buildCssVariablesResolver, buildTheme } from './theme'

const valladolid = structuredClone(DEFAULT_APPEARANCE)
valladolid.colors.light.marca = '#5c068c'
valladolid.colors.light['marca-oscuro'] = '#3f0461'
valladolid.colors.light.fondo = '#fafafa'
valladolid.header = 'brand'
valladolid.radius = { controls: 2, cards: 12 }
valladolid.font_family = '"Trebuchet MS", Arial, sans-serif'

describe('tema desde la apariencia', () => {
  it('usa la marca como color principal, con sus tonos claro y oscuro', () => {
    const theme = buildTheme(valladolid)
    expect(theme.primaryColor).toBe('brand')
    expect(theme.colors!.brand![8]).toBe('#5c068c')
    expect(theme.colors!.brand![9]).toBe('#3f0461')
    expect(theme.colors!.brand![4]).toBe(valladolid.colors.dark.marca)
    expect(theme.radius).toMatchObject({ sm: rem(2), md: rem(12) })
    expect(theme.fontFamily).toBe('"Trebuchet MS", Arial, sans-serif')
  })

  it('lleva los tokens a variables CSS de cada modo', () => {
    const merged = mergeMantineTheme(DEFAULT_THEME, createTheme(buildTheme(valladolid)))
    const vars = buildCssVariablesResolver(valladolid)(merged)
    expect(vars.light['--mantine-color-body']).toBe('#fafafa')
    expect(vars.dark['--mantine-color-body']).toBe(valladolid.colors.dark.fondo)
    // Cabecera de color de marca con texto legible encima, en los dos modos.
    expect(vars.light['--cm-header-bg']).toBe('#5c068c')
    expect(vars.dark['--cm-header-bg']).toBe('#5c068c')
    expect(contrastRatio(vars.light['--cm-header-text']!, '#5c068c')).toBeGreaterThanOrEqual(4.5)
    // El texto de los botones rellenos con la marca también cumple.
    expect(
      contrastRatio(vars.light['--cm-color-brand-contrast']!, '#5c068c'),
    ).toBeGreaterThanOrEqual(4.5)
  })
})
