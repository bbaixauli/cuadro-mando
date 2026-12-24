import {
  Card,
  createTheme,
  type CSSVariablesResolver,
  darken,
  defaultVariantColorsResolver,
  DEFAULT_THEME,
  lighten,
  type MantineColorsTuple,
  type MantineTheme,
  type MantineThemeOverride,
  Modal,
  Notification,
  Pagination,
  Paper,
  parseThemeColor,
  rem,
  type VariantColorsResolver,
} from '@mantine/core'
import type { Appearance, Palette } from '../api/appearance'
import { DEFAULT_APPEARANCE } from '../api/appearance'
import i18n from '../i18n'
import { readableOn, textOnFill } from './contrast'

/**
 * Tema de Mantine a partir de la apariencia configurada (#96, docs/plan-estilos.md).
 *
 * - El color principal (`brand`) se construye con la `marca` de cada modo en el tono que Mantine
 *   usa para los rellenos (8 en claro, 4 en oscuro) y `marca-oscuro` en el siguiente (hover).
 * - Los tokens del manual se aplican como variables CSS (`cssVariablesResolver`): texto, texto
 *   secundario, enlaces, fondos, bordes, foco y colores de estado.
 * - Todo texto sobre un relleno o sobre las variantes `light`/`outline` se calcula con la
 *   fórmula de WCAG (`contrast.ts`), así cualquier color configurado cumple AA.
 */

const LIGHT_SHADE = 8
const DARK_SHADE = 4

function brandColors(appearance: Appearance): MantineColorsTuple {
  const light = appearance.colors.light
  const dark = appearance.colors.dark
  return [
    lighten(light.marca, 0.92),
    lighten(light.marca, 0.82),
    lighten(light.marca, 0.65),
    lighten(light.marca, 0.45),
    dark.marca,
    dark['marca-oscuro'],
    lighten(light.marca, 0.2),
    lighten(light.marca, 0.1),
    light.marca,
    light['marca-oscuro'],
  ]
}

/**
 * Mantine elige el texto de los rellenos (blanco o negro) una sola vez, con el tono claro, y en
 * oscuro deja texto blanco sobre tonos claros. Aquí sale de una variable por color y por modo.
 */
const variantColorResolver: VariantColorsResolver = (input) => {
  const result = defaultVariantColorsResolver(input)
  const parsed = parseThemeColor({
    color: input.color || input.theme.primaryColor,
    theme: input.theme,
  })
  if (input.variant === 'filled' && parsed.isThemeColor && parsed.shade === undefined) {
    return { ...result, color: `var(--cm-color-${parsed.color}-contrast)` }
  }
  return result
}

export function buildTheme(appearance: Appearance = DEFAULT_APPEARANCE): MantineThemeOverride {
  return createTheme({
    colors: { brand: brandColors(appearance) },
    primaryColor: 'brand',
    primaryShade: { light: LIGHT_SHADE, dark: DARK_SHADE },
    variantColorResolver,
    autoContrast: true,
    // Con luminancia ≤ 0,18 el blanco da ≥ 4,5:1 y por encima el negro también. Mantine usa 0,3.
    luminanceThreshold: 0.18,
    respectReducedMotion: true,
    // Controles (sm) y tarjetas y diálogos (md).
    defaultRadius: 'sm',
    radius: {
      ...DEFAULT_THEME.radius,
      sm: rem(appearance.radius.controls),
      md: rem(appearance.radius.cards),
    },
    fontFamily: appearance.font_family,
    fontFamilyMonospace: appearance.font_family_mono,
    headings: {
      fontFamily: appearance.font_family,
      sizes: {
        h1: { fontSize: '1.75rem', lineHeight: '1.25' },
        h2: { fontSize: '1.375rem', lineHeight: '1.3' },
        h3: { fontSize: '1.125rem', lineHeight: '1.35' },
        h4: { fontSize: '1rem', lineHeight: '1.4' },
        h5: { fontSize: '0.875rem', lineHeight: '1.45' },
      },
    },
    components: {
      Card: Card.extend({ defaultProps: { radius: 'md' } }),
      Paper: Paper.extend({ defaultProps: { radius: 'md' } }),
      // Nombre accesible del botón de cerrar (axe: button-name) en todos los diálogos.
      Modal: Modal.extend({
        defaultProps: { radius: 'md', closeButtonProps: { 'aria-label': i18n.t('common.close') } },
      }),
      // Y en los avisos (notifications.show), que usan Notification.
      Notification: Notification.extend({
        defaultProps: { closeButtonProps: { 'aria-label': i18n.t('common.close') } },
      }),
      // Los botones de anterior, siguiente, primera y última solo llevan un icono.
      Pagination: Pagination.extend({
        defaultProps: {
          getControlProps: (control: 'first' | 'previous' | 'next' | 'last') => ({
            'aria-label': i18n.t(`pagination.${control}`),
          }),
        },
      }),
    },
  })
}

/** El tema por defecto (pruebas y arranque). */
export const theme = buildTheme()

/** Colores de Mantine que hacen de colores de estado del manual. */
const STATUS: [string, keyof Palette][] = [
  ['red', 'error'],
  ['green', 'exito'],
  ['teal', 'exito'],
  ['yellow', 'aviso'],
  ['orange', 'aviso'],
  ['blue', 'info'],
  ['cyan', 'info'],
]

function schemeVariables(
  mantineTheme: MantineTheme,
  appearance: Appearance,
  scheme: 'light' | 'dark',
): Record<string, string> {
  const p = appearance.colors[scheme]
  const variables: Record<string, string> = {}

  // Texto de rellenos y de las variantes light/outline de toda la paleta, con contraste AA.
  for (const [name, shades] of Object.entries(mantineTheme.colors)) {
    if (scheme === 'light') {
      const fill = shades[LIGHT_SHADE]
      variables[`--cm-color-${name}-contrast`] = textOnFill(fill)
      variables[`--mantine-color-${name}-light-color`] = readableOn(shades[9], shades[1])
      variables[`--mantine-color-${name}-text`] = readableOn(fill, p.fondo)
      variables[`--mantine-color-${name}-outline`] = readableOn(fill, p.fondo)
    } else {
      variables[`--cm-color-${name}-contrast`] = textOnFill(shades[DARK_SHADE])
      variables[`--mantine-color-${name}-text`] = readableOn(shades[DARK_SHADE], p.fondo)
    }
  }

  // Colores de estado del manual (avisos, insignias, texto de color, botón de borrar).
  for (const [name, token] of STATUS) {
    const shades = mantineTheme.colors[name]!
    const color = p[token]
    variables[`--mantine-color-${name}-text`] = readableOn(color, p.fondo)
    variables[`--mantine-color-${name}-light-color`] =
      scheme === 'light' ? readableOn(color, shades[1]) : readableOn(color, darken(shades[9], 0.5))
    if (scheme === 'light')
      variables[`--mantine-color-${name}-outline`] = readableOn(color, p.fondo)
  }
  variables['--mantine-color-red-filled'] = p.error
  variables['--mantine-color-red-filled-hover'] =
    scheme === 'light' ? darken(p.error, 0.1) : lighten(p.error, 0.1)
  variables['--cm-color-red-contrast'] = textOnFill(p.error)

  const brandHeader = appearance.header === 'brand'
  return {
    ...variables,
    '--mantine-color-body': p.fondo,
    '--mantine-color-text': p.texto,
    '--mantine-color-dimmed': p['texto-secundario'],
    '--mantine-color-anchor': p.enlace,
    '--mantine-color-error': p.error,
    '--cm-color-border-control': p['borde-control'],
    '--cm-color-focus': p.foco,
    '--cm-color-brand': p.marca,
    '--cm-color-brand-soft': p['marca-suave'],
    '--cm-color-surface-alt': p['fondo-alt'],
    // Cabecera de color: siempre la marca clara (el manual no prevé otra) con su texto.
    '--cm-header-bg': brandHeader ? appearance.colors.light.marca : p.fondo,
    '--cm-header-text': brandHeader ? textOnFill(appearance.colors.light.marca) : p.texto,
  }
}

export function buildCssVariablesResolver(
  appearance: Appearance = DEFAULT_APPEARANCE,
): CSSVariablesResolver {
  return (mantineTheme) => ({
    variables: {},
    light: schemeVariables(mantineTheme, appearance, 'light'),
    dark: schemeVariables(mantineTheme, appearance, 'dark'),
  })
}

export const cssVariablesResolver = buildCssVariablesResolver()
