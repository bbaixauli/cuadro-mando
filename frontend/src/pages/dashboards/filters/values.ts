/**
 * Valores de los filtros globales (los mismos que interpreta el servidor):
 *
 * - `date_range`: `{from, to}` (fechas ISO, cualquiera puede faltar) o `{preset, n}`.
 * - `values`: lista de valores; vacía, sin filtro.
 * - `number_range`: `{min, max}`.
 *
 * `null` es «sin filtro». Si el visor no manda un filtro, el servidor aplica su valor inicial.
 */

import type { DashboardSpec, GlobalFilter } from '../../../api/dashboards'

export const DATE_PRESETS = [
  'today',
  'yesterday',
  'this_week',
  'this_month',
  'last_month',
  'this_quarter',
  'this_year',
  'last_year',
  'last_n_days',
] as const
export type DatePreset = (typeof DATE_PRESETS)[number]

export interface DateRange {
  from?: string | null
  to?: string | null
}
export interface DatePresetValue {
  preset: DatePreset
  n?: number | null
}
export type DateValue = DateRange | DatePresetValue
export interface NumberRange {
  min?: number | null
  max?: number | null
}
export type FilterValue = DateValue | unknown[] | NumberRange | null
export type FilterValues = Record<string, FilterValue>

export const DEFAULT_LAST_DAYS = 30

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v)

const isDate = (v: unknown): v is string => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}/.test(v)

const isNumber = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/**
 * Valor válido para el tipo del filtro, o `null` (sin filtro) si no lo es o está vacío. Sirve
 * para los valores iniciales guardados y para lo que llegue de fuera (la URL).
 */
export function normalize(type: GlobalFilter['type'], value: unknown): FilterValue {
  switch (type) {
    case 'date_range': {
      if (!isObject(value)) return null
      if (typeof value.preset === 'string') {
        const preset = DATE_PRESETS.find((p) => p === value.preset)
        if (!preset) return null
        if (preset !== 'last_n_days') return { preset }
        const n = isNumber(value.n) && value.n >= 1 ? Math.round(value.n) : DEFAULT_LAST_DAYS
        return { preset, n }
      }
      const from = isDate(value.from) ? value.from.slice(0, 10) : null
      const to = isDate(value.to) ? value.to.slice(0, 10) : null
      return from || to ? { from, to } : null
    }
    case 'values': {
      const list = (Array.isArray(value) ? value : [value]).filter(
        (v) => v !== null && v !== undefined && v !== '',
      )
      return list.length ? list : null
    }
    case 'number_range': {
      if (!isObject(value)) return null
      const min = isNumber(value.min) ? value.min : null
      const max = isNumber(value.max) ? value.max : null
      return min === null && max === null ? null : { min, max }
    }
  }
}

/** Valores iniciales de todos los filtros. */
export function initialValues(filters: readonly GlobalFilter[]): FilterValues {
  return Object.fromEntries(filters.map((f) => [f.id, normalize(f.type, f.default)]))
}

/** ¿Difieren los valores de los iniciales? (para ofrecer «Restablecer»). */
export function differsFromInitial(filters: readonly GlobalFilter[], values: FilterValues) {
  const initial = initialValues(filters)
  return filters.some(
    (f) => JSON.stringify(initial[f.id] ?? null) !== JSON.stringify(values[f.id] ?? null),
  )
}

/**
 * Los valores que afectan a un componente: solo los de los filtros que apuntan a él, para que
 * cambiar otro filtro no repita su consulta. Explícitos (también `null`), en orden fijo.
 */
export function valuesFor(
  spec: Pick<DashboardSpec, 'filters'>,
  componentId: string,
  values: FilterValues,
): FilterValues {
  const result: FilterValues = {}
  for (const f of spec.filters) {
    if (f.targets.some((t) => t.component_id === componentId)) result[f.id] = values[f.id] ?? null
  }
  return result
}

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

const addDays = (d: Date, days: number) =>
  new Date(d.getFullYear(), d.getMonth(), d.getDate() + days)

/** Intervalo (ambos incluidos, ISO) de un atajo: el mismo cálculo que el servidor. */
export function presetRange(preset: DatePreset, today: Date, n?: number | null): [string, string] {
  const y = today.getFullYear()
  const m = today.getMonth()
  switch (preset) {
    case 'today':
      return [iso(today), iso(today)]
    case 'yesterday': {
      const day = addDays(today, -1)
      return [iso(day), iso(day)]
    }
    case 'this_week':
      // Semanas de lunes a domingo.
      return [iso(addDays(today, -((today.getDay() + 6) % 7))), iso(today)]
    case 'this_month':
      return [iso(new Date(y, m, 1)), iso(today)]
    case 'last_month':
      return [iso(new Date(y, m - 1, 1)), iso(new Date(y, m, 0))]
    case 'this_quarter':
      return [iso(new Date(y, m - (m % 3), 1)), iso(today)]
    case 'this_year':
      return [iso(new Date(y, 0, 1)), iso(today)]
    case 'last_year':
      return [iso(new Date(y - 1, 0, 1)), iso(new Date(y - 1, 11, 31))]
    case 'last_n_days': {
      const days = Math.max(1, Math.round(n ?? DEFAULT_LAST_DAYS))
      return [iso(addDays(today, -(days - 1))), iso(today)]
    }
  }
}

/** Clave estable de un valor de opción (distingue `1` de `"1"`). */
export const optionKey = (value: unknown) => JSON.stringify(value)

/** Prefijo de los parámetros de la URL con valores de filtros: `?f.periodo={"preset":…}`. */
export const PARAM_PREFIX = 'f.'

/**
 * Valores de los filtros según la URL (para compartir lo que se ve): los que no aparecen, o no
 * valen, toman su valor inicial; `null` en la URL es «sin filtro».
 */
export function valuesFromParams(
  filters: readonly GlobalFilter[],
  params: URLSearchParams,
): FilterValues {
  const values = initialValues(filters)
  for (const f of filters) {
    const raw = params.get(PARAM_PREFIX + f.id)
    if (raw === null) continue
    try {
      values[f.id] = normalize(f.type, JSON.parse(raw))
    } catch {
      // Valor manipulado o cortado: se queda el inicial.
    }
  }
  return values
}

/** Parámetros de la URL con los valores que difieren del inicial (y el resto intacto). */
export function valuesToParams(
  filters: readonly GlobalFilter[],
  values: FilterValues,
  params: URLSearchParams,
): URLSearchParams {
  const next = new URLSearchParams(params)
  for (const key of [...next.keys()]) if (key.startsWith(PARAM_PREFIX)) next.delete(key)
  const initial = initialValues(filters)
  for (const f of filters) {
    const value = values[f.id] ?? null
    if (JSON.stringify(value) !== JSON.stringify(initial[f.id] ?? null))
      next.set(PARAM_PREFIX + f.id, JSON.stringify(value))
  }
  return next
}
