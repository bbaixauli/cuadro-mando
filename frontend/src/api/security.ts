import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Security = components['schemas']['SecurityOut']
export type SecurityIn = components['schemas']['SecurityIn']
export type RowRuleIn = components['schemas']['RowRuleIn']
export type RowRuleSource = components['schemas']['RowRuleSource']
export type AggRuleIn = components['schemas']['AggRuleIn']
export type LlmAccessIn = components['schemas']['LlmAccessIn']

const key = (datasetId: number) => ['datasets', datasetId, 'security'] as const
const path = (datasetId: number) => ({ params: { path: { dataset_id: datasetId } } })

export function useSecurity(datasetId: number) {
  return useQuery({
    queryKey: key(datasetId),
    queryFn: async () =>
      unwrap(await api.GET('/api/v1/datasets/{dataset_id}/security', path(datasetId))),
  })
}

export function useSaveSecurity(datasetId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: SecurityIn) =>
      unwrap(await api.PUT('/api/v1/datasets/{dataset_id}/security', { ...path(datasetId), body })),
    onSuccess: (saved) => {
      queryClient.setQueryData(key(datasetId), saved)
      return queryClient.invalidateQueries({ queryKey: ['datasets', datasetId, 'rows'] })
    },
    meta: { silent: true },
  })
}

/** Si el dataset se puede analizar con el LLM y qué columnas se enmascaran. */
export function useSaveLlmAccess(datasetId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: LlmAccessIn) =>
      unwrap(
        await api.PUT('/api/v1/datasets/{dataset_id}/security/llm', { ...path(datasetId), body }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(key(datasetId), saved)
      return queryClient.invalidateQueries({ queryKey: ['datasets', 'detail', datasetId] })
    },
    meta: { silent: true },
  })
}
