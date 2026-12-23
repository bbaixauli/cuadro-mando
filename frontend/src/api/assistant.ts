import { useMutation } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type SqlAssistRequest = components['schemas']['SqlAssistRequest']
export type SqlAssistResult = components['schemas']['SqlAssistResult']
export type DashboardAssistRequest = components['schemas']['DashboardAssistRequest']
export type DashboardAssistResult = components['schemas']['DashboardAssistResult']

/** Propuesta de SQL del asistente (no se guarda ni se ejecuta). */
export function useAssistSql() {
  return useMutation({
    mutationFn: async (body: SqlAssistRequest) =>
      unwrap(await api.POST('/api/v1/assistant/sql', { body })),
  })
}

/** Propuesta de cuadro de mando del asistente (no se crea hasta aceptarla). */
export function useAssistDashboard() {
  return useMutation({
    mutationFn: async (body: DashboardAssistRequest) =>
      unwrap(await api.POST('/api/v1/assistant/dashboard', { body })),
  })
}
