import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Appearance = components['schemas']['AppearanceOut']
export type AppearanceSettings = components['schemas']['Appearance']
export type AppearanceExport = components['schemas']['AppearanceExport']
export type Palette = components['schemas']['Palette']
export type PaletteToken = keyof Palette
export type ImageKind = components['schemas']['ImageKind']

const STORAGE_KEY = 'cm.appearance'
const appearanceKey = ['appearance'] as const

/** Valores por defecto (los del servidor sin configurar), mientras llega la configuración. */
export const DEFAULT_APPEARANCE: Appearance = {
  app_name: 'Cuadro de mando',
  subtitle: 'Cuadros de mando y explotación de información',
  organization: null,
  header: 'light',
  color_scheme: 'auto',
  font_family: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
  font_family_mono: 'ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace',
  radius: { controls: 4, cards: 8 },
  colors: {
    light: {
      marca: '#1971c2',
      'marca-oscuro': '#1864ab',
      enlace: '#1864ab',
      'marca-suave': '#e7f5ff',
      texto: '#212529',
      'texto-secundario': '#5c636a',
      'borde-control': '#868e96',
      fondo: '#ffffff',
      'fondo-alt': '#f8f9fa',
      foco: '#005fcc',
      error: '#b3261e',
      exito: '#1e6b3a',
      aviso: '#8a5a00',
      info: '#0b5c8a',
    },
    dark: {
      marca: '#4dabf7',
      'marca-oscuro': '#74c0fc',
      enlace: '#74c0fc',
      'marca-suave': '#1c3a55',
      texto: '#e9ecef',
      'texto-secundario': '#a6a7ab',
      'borde-control': '#6b7078',
      fondo: '#242424',
      'fondo-alt': '#2e2e2e',
      foco: '#74c0fc',
      error: '#ff8787',
      exito: '#69db7c',
      aviso: '#ffd43b',
      info: '#66d9e8',
    },
  },
  footer: { unit: null, accessibility_url: null, support_text: null, support_url: null },
  login_notice: null,
  images: { logo_light: null, logo_dark: null, favicon: null },
}

function cached(): Appearance | undefined {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as Appearance) : undefined
  } catch {
    return undefined
  }
}

/**
 * Apariencia de la aplicación (pública). Mientras se carga se usa la última conocida (guardada en
 * el navegador) o la de por defecto, así no hay parpadeo al recargar ni se bloquea la interfaz.
 */
export function useAppearance(): Appearance {
  return useAppearanceQuery().data ?? DEFAULT_APPEARANCE
}

/** La consulta completa: la pantalla de administración espera a la configuración real. */
export function useAppearanceQuery() {
  return useQuery({
    queryKey: appearanceKey,
    queryFn: async () => {
      const appearance = unwrap(await api.GET('/api/v1/appearance'))
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(appearance))
      } catch {
        // Sin almacenamiento (modo privado estricto): no pasa nada.
      }
      return appearance
    },
    placeholderData: cached,
    staleTime: 5 * 60_000,
    meta: { silent: true },
  })
}

/** URL de una imagen, con su huella para que el navegador no use una versión antigua. */
export function imageUrl(appearance: Appearance, kind: ImageKind): string | null {
  const sha = appearance.images[kind]
  return sha ? `/api/v1/appearance/images/${kind}?v=${sha.slice(0, 12)}` : null
}

/**
 * Logo adecuado al fondo: sobre la cabecera de color o en modo oscuro, el logo en negativo (sin
 * él no se pone ninguno: el manual no admite la versión en color sobre fondos de color); sobre
 * fondo claro, el logo en color.
 */
export function logoFor(appearance: Appearance, onColor: boolean): string | null {
  if (onColor) return imageUrl(appearance, 'logo_dark')
  return imageUrl(appearance, 'logo_light')
}

function useStore() {
  const client = useQueryClient()
  return (appearance: Appearance) => {
    client.setQueryData(appearanceKey, appearance)
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(appearance))
    } catch {
      // ignorado
    }
  }
}

export function useSaveAppearance() {
  const store = useStore()
  return useMutation({
    mutationFn: async (body: AppearanceSettings) =>
      unwrap(await api.PUT('/api/v1/appearance', { body })),
    onSuccess: store,
    meta: { silent: true },
  })
}

export function useResetAppearance() {
  const store = useStore()
  return useMutation({
    mutationFn: async () => unwrap(await api.DELETE('/api/v1/appearance')),
    onSuccess: store,
    meta: { silent: true },
  })
}

export function useUploadImage() {
  const store = useStore()
  return useMutation({
    mutationFn: async ({ kind, file }: { kind: ImageKind; file: File }) =>
      unwrap(
        await api.PUT('/api/v1/appearance/images/{kind}', {
          params: { path: { kind } },
          body: { file: file as unknown as string },
          bodySerializer: () => {
            const form = new FormData()
            form.append('file', file)
            return form
          },
        }),
      ),
    onSuccess: store,
    meta: { silent: true },
  })
}

export function useDeleteImage() {
  const store = useStore()
  return useMutation({
    mutationFn: async (kind: ImageKind) =>
      unwrap(await api.DELETE('/api/v1/appearance/images/{kind}', { params: { path: { kind } } })),
    onSuccess: store,
    meta: { silent: true },
  })
}

export async function exportAppearance(): Promise<AppearanceExport> {
  return unwrap(await api.GET('/api/v1/appearance/export'))
}

export function useImportAppearance() {
  const store = useStore()
  return useMutation({
    mutationFn: async (body: AppearanceExport) =>
      unwrap(await api.POST('/api/v1/appearance/import', { body })),
    onSuccess: store,
    meta: { silent: true },
  })
}
