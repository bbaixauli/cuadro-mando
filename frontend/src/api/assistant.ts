import { useMutation } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type SqlAssistRequest = components['schemas']['SqlAssistRequest']
export type SqlAssistResult = components['schemas']['SqlAssistResult']

/** Propuesta de SQL del asistente (no se guarda ni se ejecuta). */
export function useAssistSql() {
  return useMutation({
    mutationFn: async (body: SqlAssistRequest) =>
      unwrap(await api.POST('/api/v1/assistant/sql', { body })),
  })
}
