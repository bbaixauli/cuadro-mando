import type {
  Appearance,
  AppearanceExport,
  AppearanceSettings,
  Palette,
  PaletteToken,
} from '../../api/appearance'
import { contrastRatio } from '../../app/contrast'

export type Scheme = 'light' | 'dark'

/** Tokens en el orden del manual de estilos. */
export const TOKENS: PaletteToken[] = [
  'marca',
  'marca-oscuro',
  'enlace',
  'marca-suave',
  'texto',
  'texto-secundario',
  'borde-control',
  'fondo',
  'fondo-alt',
  'foco',
  'error',
  'exito',
  'aviso',
  'info',
]

const TEXT = 4.5
const NON_TEXT = 3

/** Las mismas reglas que comprueba el servidor al guardar (`cuadro_mando/appearance.py`). */
const RULES: [PaletteToken, PaletteToken, number][] = [
  ...(['texto', 'texto-secundario', 'enlace'] as const).flatMap((t) =>
    (['fondo', 'fondo-alt'] as const).map((bg): [PaletteToken, PaletteToken, number] => [
      t,
      bg,
      TEXT,
    ]),
  ),
  ...(['error', 'exito', 'aviso', 'info'] as const).map(
    (t): [PaletteToken, PaletteToken, number] => [t, 'fondo', TEXT],
  ),
  ['texto', 'marca-suave', TEXT],
  ['borde-control', 'fondo', NON_TEXT],
  ['foco', 'fondo', NON_TEXT],
  ['marca', 'fondo', NON_TEXT],
]

export interface ContrastCheck {
  scheme: Scheme
  color: PaletteToken
  background: PaletteToken
  ratio: number
  minimum: number
}

const HEX = /^#[0-9a-f]{6}$/i

export function isHex(value: string): boolean {
  return HEX.test(value)
}

/** Comprobaciones de contraste de un modo (las que no se pueden calcular se omiten). */
export function contrastChecks(palette: Palette, scheme: Scheme): ContrastCheck[] {
  return RULES.filter(([c, bg]) => isHex(palette[c]) && isHex(palette[bg])).map(
    ([color, background, minimum]) => ({
      scheme,
      color,
      background,
      minimum,
      ratio: contrastRatio(palette[color], palette[background]),
    }),
  )
}

/** Pares por debajo del mínimo; el modo oscuro solo si la aplicación lo ofrece. */
export function contrastProblems(settings: AppearanceSettings): ContrastCheck[] {
  const schemes: Scheme[] = settings.color_scheme === 'light' ? ['light'] : ['light', 'dark']
  return schemes.flatMap((s) =>
    contrastChecks(settings.colors![s]!, s).filter((c) => c.ratio < c.minimum),
  )
}

/** La comprobación más exigente que no pasa (o la peor) de un token como color. */
export function tokenCheck(checks: ContrastCheck[], token: PaletteToken): ContrastCheck | null {
  const own = checks.filter((c) => c.color === token)
  if (!own.length) return null
  return own.reduce((worst, c) => (c.ratio / c.minimum < worst.ratio / worst.minimum ? c : worst))
}

/** Pilas de fuentes instaladas habitualmente (no se descargan fuentes web). */
export const FONT_PRESETS = [
  'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
  '"Trebuchet MS", "Segoe UI", Arial, sans-serif',
  'Arial, Helvetica, sans-serif',
  'Verdana, Geneva, sans-serif',
  'Georgia, "Times New Roman", serif',
]

export const MONO_PRESETS = [
  'ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace',
  'Consolas, "Courier New", monospace',
]

/** Valores del formulario: la configuración sin las huellas de las imágenes. */
export function toSettings(appearance: Appearance): Required<AppearanceSettings> {
  const { images: _images, ...settings } = appearance
  return {
    ...settings,
    organization: settings.organization ?? null,
    footer: {
      unit: settings.footer.unit ?? null,
      accessibility_url: settings.footer.accessibility_url ?? null,
      support_text: settings.footer.support_text ?? null,
      support_url: settings.footer.support_url ?? null,
    },
  } as Required<AppearanceSettings>
}

/** Los textos vacíos se envían como null (el servidor los trata igual). */
export function cleanSettings(values: AppearanceSettings): AppearanceSettings {
  const empty = (v: string | null | undefined) => (v?.trim() ? v.trim() : null)
  return {
    ...values,
    subtitle: empty(values.subtitle),
    organization: empty(values.organization),
    login_notice: empty(values.login_notice),
    footer: {
      unit: empty(values.footer?.unit),
      accessibility_url: empty(values.footer?.accessibility_url),
      support_text: empty(values.footer?.support_text),
      support_url: empty(values.footer?.support_url),
    },
  }
}

/** Lee un JSON importado: el de «Exportar» o solo la configuración. */
export function parseImport(text: string): AppearanceExport {
  const value: unknown = JSON.parse(text)
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('not-an-object')
  }
  return value as AppearanceExport
}
