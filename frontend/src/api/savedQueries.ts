import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type QuerySummary = components['schemas']['QuerySummary']
export type QueryDetail = components['schemas']['QueryDetail']
export type QueryCreate = components['schemas']['QueryCreate']
export type QueryUpdate = components['schemas']['QueryUpdate']
export type ParameterDef = components['schemas']['ParameterDef']
export type ParamType = components['schemas']['ParamType']
export type ColumnMeta = components['schemas']['ColumnMeta']
export type ColumnType = components['schemas']['ColumnType']
export type ValidateResult = components['schemas']['ValidateResult']
export type PreviewRequest = components['schemas']['PreviewRequest']
export type PreviewResult = components['schemas']['PreviewResult']
export type ObjectPermission = components['schemas']['ObjectPermission']
export type RetentionIn = components['schemas']['RetentionIn']
export type QueryVersionSummary = components['schemas']['QueryVersionSummary']
export type QueryVersionDetail = components['schemas']['QueryVersionDetail']

export const PARAM_TYPES: ParamType[] = [
  'string',
  'integer',
  'number',
  'date',
  'datetime',
  'boolean',
]

const key = ['saved-queries'] as const

export function useSavedQueries() {
  return useQuery({
    queryKey: [...key, 'list'],
    queryFn: async () => unwrap(await api.GET('/api/v1/queries')),
  })
}

export function useSavedQuery(id: number | null) {
  return useQuery({
    queryKey: [...key, 'detail', id],
    queryFn: async () =>
      unwrap(await api.GET('/api/v1/queries/{query_id}', { params: { path: { query_id: id! } } })),
    enabled: id !== null,
  })
}

/** Conexiones activas entre las que elegir al crear una consulta. */
export function useAvailableConnections(enabled = true) {
  return useQuery({
    queryKey: ['connections', 'available'],
    queryFn: async () => unwrap(await api.GET('/api/v1/connections/available')),
    enabled,
  })
}

export function useSaveQuery() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, body }: { id?: number; body: QueryCreate | QueryUpdate }) =>
      id === undefined
        ? unwrap(await api.POST('/api/v1/queries', { body: body as QueryCreate }))
        : unwrap(
            await api.PATCH('/api/v1/queries/{query_id}', {
              params: { path: { query_id: id } },
              body,
            }),
          ),
    onSuccess: (saved) => {
      queryClient.setQueryData([...key, 'detail', saved.id], saved)
      void queryClient.invalidateQueries({ queryKey: [...key, 'versions', saved.id] })
      return queryClient.invalidateQueries({ queryKey: [...key, 'list'] })
    },
    meta: { silent: true },
  })
}

export function useDeleteQuery() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.DELETE('/api/v1/queries/{query_id}', { params: { path: { query_id: id } } }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key }),
  })
}

export function useValidateSql() {
  return useMutation({
    mutationFn: async (body: components['schemas']['ValidateRequest']) =>
      unwrap(await api.POST('/api/v1/queries/validate', { body })),
    meta: { silent: true },
  })
}

export function usePreview() {
  return useMutation({
    mutationFn: async (body: PreviewRequest) =>
      unwrap(await api.POST('/api/v1/queries/preview', { body })),
    meta: { silent: true },
  })
}

/** Versiones de la definición de una consulta, la más reciente primero. */
export function useQueryVersions(id: number) {
  return useQuery({
    queryKey: [...key, 'versions', id],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/queries/{query_id}/versions', {
          params: { path: { query_id: id } },
        }),
      ),
  })
}

export function useQueryVersion(id: number, version: number | null) {
  return useQuery({
    queryKey: [...key, 'versions', id, version],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/queries/{query_id}/versions/{number}', {
          params: { path: { query_id: id, number: version! } },
        }),
      ),
    enabled: version !== null,
    staleTime: Infinity, // una versión no cambia nunca
  })
}

/** Restaura una versión: crea otra nueva con su definición. */
export function useRestoreVersion() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, version }: { id: number; version: number }) =>
      unwrap(
        await api.POST('/api/v1/queries/{query_id}/versions/{number}/restore', {
          params: { path: { query_id: id, number: version } },
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData([...key, 'detail', saved.id], saved)
      void queryClient.invalidateQueries({ queryKey: [...key, 'versions', saved.id] })
      return queryClient.invalidateQueries({ queryKey: [...key, 'list'] })
    },
    meta: { silent: true },
  })
}
