import type { TFunction } from 'i18next'
import { ApiError, NetworkError } from '../api/errors'

/** Mensaje legible para el usuario a partir de cualquier error. */
export function errorMessage(error: unknown, t: TFunction): string {
  if (error instanceof NetworkError) return t('errors.network')
  if (error instanceof ApiError) {
    return error.requestId
      ? `${error.message} (${t('errors.requestId', { requestId: error.requestId })})`
      : error.message
  }
  return t('errors.unexpected')
}
