/**
 * Formato de valores en castellano (es-ES) según el formato de la columna (`number:2`,
 * `percent:1`, `currency:EUR`, `date`, `datetime`, `time`, `text`) o, si no tiene, su tipo.
 */

export const LOCALE = 'es-ES'
export const EMPTY = '—'

const NUMERIC_TYPES = new Set(['integer', 'number', 'decimal'])
const cache = new Map<string, Intl.NumberFormat | Intl.DateTimeFormat>()

function numberFormat(key: string, options: Intl.NumberFormatOptions): Intl.NumberFormat {
  let format = cache.get(key)
  if (!format) {
    format = new Intl.NumberFormat(LOCALE, options)
    cache.set(key, format)
  }
  return format as Intl.NumberFormat
}

function dateFormat(key: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  let format = cache.get(key)
  if (!format) {
    format = new Intl.DateTimeFormat(LOCALE, options)
    cache.set(key, format)
  }
  return format as Intl.DateTimeFormat
}

export function isNumericType(type: string | null | undefined): boolean {
  return NUMERIC_TYPES.has(type ?? '')
}

/** Número de un valor de la API (los decimales pueden llegar como texto). */
export function toNumber(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'string' && value.trim() !== '') {
    const n = Number(value)
    return Number.isFinite(n) ? n : null
  }
  return null
}

/** Fecha de un valor ISO; las fechas sin hora se toman como día local, sin desfase horario. */
function toDate(value: unknown): Date | null {
  if (typeof value !== 'string' && typeof value !== 'number') return null
  const text = String(value)
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text)
  const date = day ? new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3])) : new Date(text)
  return Number.isNaN(date.getTime()) ? null : date
}

export interface FormatOptions {
  /** Notación compacta (1,2 mil; 3,4 M) para ejes y tarjetas. */
  compact?: boolean
}

export function formatValue(
  value: unknown,
  format?: string | null,
  type?: string | null,
  { compact = false }: FormatOptions = {},
): string {
  if (value === null || value === undefined || value === '') return EMPTY
  const [kind, arg] = (format ?? '').split(':')
  switch (kind) {
    case 'text':
      return String(value)
    case 'number':
    case 'percent':
    case 'currency': {
      const n = toNumber(value)
      if (n === null) return String(value)
      const digits = arg !== undefined && kind !== 'currency' ? Number(arg) : undefined
      const options: Intl.NumberFormatOptions = {
        style: kind === 'number' ? 'decimal' : kind,
        ...(kind === 'currency' ? { currency: arg } : {}),
        ...(digits !== undefined
          ? { minimumFractionDigits: digits, maximumFractionDigits: digits }
          : {}),
        ...(compact ? { notation: 'compact', maximumFractionDigits: 1 } : {}),
      }
      return numberFormat(`${format}|${compact}`, options).format(n)
    }
    case 'date':
    case 'datetime':
    case 'time':
      return formatTemporal(value, kind)
  }
  if (type === 'boolean' || typeof value === 'boolean') return value ? 'Sí' : 'No'
  if (isNumericType(type) || typeof value === 'number') {
    const n = toNumber(value)
    if (n === null) return String(value)
    const options: Intl.NumberFormatOptions = compact
      ? { notation: 'compact', maximumFractionDigits: 1 }
      : { maximumFractionDigits: type === 'integer' ? 0 : 2 }
    return numberFormat(`auto|${type}|${compact}`, options).format(n)
  }
  if (type === 'date' || type === 'datetime') return formatTemporal(value, type)
  return String(value)
}

function formatTemporal(value: unknown, kind: 'date' | 'datetime' | 'time'): string {
  if (kind === 'time') {
    const text = String(value)
    return /^\d{2}:\d{2}/.test(text) ? text.slice(0, 5) : text
  }
  const date = toDate(value)
  if (!date) return String(value)
  return kind === 'date'
    ? dateFormat('date', { dateStyle: 'short' }).format(date)
    : dateFormat('datetime', { dateStyle: 'short', timeStyle: 'short' }).format(date)
}

/** Variación relativa entre dos valores (null si no se puede calcular). */
export function relativeChange(current: number | null, previous: number | null): number | null {
  if (current === null || previous === null || previous === 0) return null
  return (current - previous) / Math.abs(previous)
}

export function formatChange(change: number): string {
  const text = numberFormat('change', {
    style: 'percent',
    maximumFractionDigits: 1,
    signDisplay: 'exceptZero',
  }).format(change)
  return text
}

/** Proporción (0-1) como porcentaje con un decimal: «46,2 %». */
export function formatShare(share: number): string {
  return numberFormat('share', { style: 'percent', maximumFractionDigits: 1 }).format(share)
}

/** Mes y año («ene 2026») de una fecha ISO. */
export function formatMonth(value: unknown): string {
  const date = toDate(value)
  return date
    ? dateFormat('month', { month: 'short', year: 'numeric' }).format(date)
    : String(value)
}
