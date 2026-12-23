import { useMutation } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type SqlAssistRequest = components['schemas']['SqlAssistRequest']
export type SqlAssistResult = components['schemas']['SqlAssistResult']
export type DashboardAssistRequest = components['schemas']['DashboardAssistRequest']
export type DashboardAssistResult = components['schemas']['DashboardAssistResult']
export type AnalysisResult = components['schemas']['AnalysisResult']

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

/** Análisis con LLM de un dataset o de un cuadro de mando (con sus filtros). */
export type AnalysisTarget =
  | { kind: 'dataset'; id: number }
  | { kind: 'dashboard'; id: number; values: Record<string, unknown>; draft?: boolean }

export function useAnalyze(target: AnalysisTarget) {
  return useMutation({
    mutationFn: async (question: string | null) =>
      target.kind === 'dataset'
        ? unwrap(
            await api.POST('/api/v1/assistant/analysis/datasets/{dataset_id}', {
              params: { path: { dataset_id: target.id } },
              body: { question },
            }),
          )
        : unwrap(
            await api.POST('/api/v1/assistant/analysis/dashboards/{dashboard_id}', {
              params: {
                path: { dashboard_id: target.id },
                query: { draft: target.draft ?? false },
              },
              body: { question, values: target.values },
            }),
          ),
  })
}
