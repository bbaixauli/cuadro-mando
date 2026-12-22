import type { components } from './schema'

type ErrorBody = components['schemas']['ErrorBody']

/** Error devuelto por la API con el formato común `{"error": {...}}`. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly detail: unknown
  readonly requestId: string | undefined

  constructor(status: number, body: Partial<ErrorBody> | undefined, fallbackMessage: string) {
    super(body?.message ?? fallbackMessage)
    this.name = 'ApiError'
    this.status = status
    this.code = body?.code ?? 'unknown_error'
    this.detail = body?.detail
    this.requestId = body?.request_id ?? undefined
  }
}

/** Error de red: la API no responde. */
export class NetworkError extends Error {
  constructor(cause: unknown) {
    super('No se puede conectar con el servidor', { cause })
    this.name = 'NetworkError'
  }
}

export function isErrorEnvelope(value: unknown): value is { error: ErrorBody } {
  return (
    typeof value === 'object' &&
    value !== null &&
    'error' in value &&
    typeof (value as { error: unknown }).error === 'object'
  )
}
