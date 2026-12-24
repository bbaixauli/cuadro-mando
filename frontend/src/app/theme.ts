import {
  Card,
  createTheme,
  type CSSVariablesResolver,
  defaultVariantColorsResolver,
  type MantineTheme,
  Modal,
  Pagination,
  Paper,
  parseThemeColor,
  type VariantColorsResolver,
} from '@mantine/core'
import i18n from '../i18n'
import { readableOn, textOnFill } from './contrast'

const LIGHT_SHADE = 8
const DARK_SHADE = 4
const DARK_SURFACE = '#242424' // fondo de tarjetas y campos en oscuro (dark-7)

/**
 * Mantine elige el texto de los rellenos (blanco o negro) una sola vez, con el tono claro, y
 * en oscuro deja texto blanco sobre tonos claros. Aquí el texto sale de una variable por color
 * y por modo (`--cm-color-<color>-contrast`).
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

/**
 * Tema por defecto: los azules y grises de Mantine, ajustados para cumplir WCAG 2.1 AA
 * (docs/plan-estilos.md). El botón principal usa el tono 8 (blanco sobre #1971C2: 5,02:1) en
 * lugar del 6 (3,56:1), y `autoContrast` elige texto blanco o negro según el fondo.
 */
export const theme = createTheme({
  primaryColor: 'blue',
  primaryShade: { light: LIGHT_SHADE, dark: DARK_SHADE },
  variantColorResolver,
  autoContrast: true,
  // Con luminancia ≤ 0,18 el blanco da ≥ 4,5:1 y por encima el negro también: así cualquier
  // color de relleno (insignias, botones) tiene un texto que cumple AA. Mantine usa 0,3.
  luminanceThreshold: 0.18,
  respectReducedMotion: true,
  // 4 px en controles y 8 px en tarjetas y diálogos.
  defaultRadius: 'sm',
  fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
  fontFamilyMonospace: 'ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace',
  headings: {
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
    Modal: Modal.extend({ defaultProps: { radius: 'md' } }),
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

/**
 * Colores de la paleta que Mantine deja por debajo de 4,5:1 en claro (el texto de las variantes
 * `light` y `outline` y el de `c="red"`…) y el texto de cada relleno, calculados con la fórmula
 * de WCAG para cualquier color del tema.
 */
function paletteVariables(
  mantineTheme: MantineTheme,
  scheme: 'light' | 'dark',
): Record<string, string> {
  const variables: Record<string, string> = {}
  for (const [name, shades] of Object.entries(mantineTheme.colors)) {
    if (scheme === 'light') {
      const fill = shades[LIGHT_SHADE]
      variables[`--cm-color-${name}-contrast`] = textOnFill(fill)
      variables[`--mantine-color-${name}-light-color`] = readableOn(shades[9], shades[1])
      variables[`--mantine-color-${name}-text`] = readableOn(fill, '#ffffff')
      variables[`--mantine-color-${name}-outline`] = readableOn(fill, '#ffffff')
    } else {
      variables[`--cm-color-${name}-contrast`] = textOnFill(shades[DARK_SHADE])
      variables[`--mantine-color-${name}-text`] = readableOn(shades[DARK_SHADE], DARK_SURFACE)
    }
  }
  return variables
}

/** Tokens que Mantine no expone en el tema (colores de texto secundario, bordes y foco). */
export const cssVariablesResolver: CSSVariablesResolver = (mantineTheme) => ({
  variables: {},
  light: {
    ...paletteVariables(mantineTheme, 'light'),
    '--mantine-color-dimmed': '#5c636a', // 6,09:1 sobre blanco (gray-6 da 3,32:1)
    '--mantine-color-error': 'var(--mantine-color-red-9)', // 5,46:1 (red-6 da 3,28:1)
    '--cm-color-border-control': '#868e96', // 3,32:1 (gray-4 da 1,49:1)
    '--cm-color-focus': '#005fcc',
    '--cm-color-brand-soft': 'var(--mantine-color-blue-0)',
  },
  dark: {
    ...paletteVariables(mantineTheme, 'dark'),
    '--mantine-color-dimmed': '#a6a7ab', // 6,46:1 sobre #242424 (dark-2 da 4,04:1)
    '--mantine-color-error': 'var(--mantine-color-red-4)', // 6,7:1 (red-8 da 3,43:1)
    '--cm-color-border-control': '#6b7078', // 3,11:1 sobre #242424
    '--cm-color-focus': '#74c0fc',
    '--cm-color-brand-soft': 'rgba(77, 171, 247, 0.15)',
  },
})
