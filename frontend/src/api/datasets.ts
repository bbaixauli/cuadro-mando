import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Dataset = components['schemas']['DatasetOut']
export type DatasetColumn = components['schemas']['DatasetColumn']

/** Datasets que el usuario puede ver (con sus columnas si tienen snapshot). */
export function useDatasets(enabled = true) {
  return useQuery({
    queryKey: ['datasets', 'list'],
    queryFn: async () => unwrap(await api.GET('/api/v1/datasets')),
    enabled,
  })
}

/** Un dataset (con su política de datos para el usuario). */
export function useDataset(datasetId: number | null, enabled = true) {
  return useQuery({
    queryKey: ['datasets', 'detail', datasetId],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/datasets/{dataset_id}', {
          params: { path: { dataset_id: datasetId! } },
        }),
      ),
    enabled: enabled && datasetId !== null,
  })
}

export type DatasetSnapshot = components['schemas']['SnapshotOut']

/** Snapshots de un dataset, los más recientes primero (también los fallidos). */
export function useDatasetSnapshots(datasetId: number | null) {
  return useQuery({
    queryKey: ['datasets', 'snapshots', datasetId],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/datasets/{dataset_id}/snapshots', {
          params: { path: { dataset_id: datasetId! }, query: { limit: 200 } },
        }),
      ),
    enabled: datasetId !== null,
  })
}

export type CombinedDefinition = components['schemas']['CombinedDefinition']
export type CombinedIn = components['schemas']['CombinedIn']
export type DatasetResult = components['schemas']['DatasetResultOut']

/** Primeras filas de una definición de dataset combinado, sin guardarla. */
export function usePreviewCombined() {
  return useMutation({
    mutationFn: async (definition: CombinedDefinition) =>
      unwrap(await api.POST('/api/v1/datasets/preview', { body: { definition, limit: 50 } })),
    meta: { silent: true },
  })
}

/** Crea (sin `id`) o modifica un dataset combinado. */
export function useSaveCombined() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, body }: { id?: number; body: CombinedIn }) =>
      id === undefined
        ? unwrap(await api.POST('/api/v1/datasets', { body }))
        : unwrap(
            await api.PUT('/api/v1/datasets/{dataset_id}', {
              params: { path: { dataset_id: id } },
              body,
            }),
          ),
    onSuccess: (saved) => {
      queryClient.setQueryData(['datasets', 'detail', saved.id], saved)
      return queryClient.invalidateQueries({ queryKey: ['datasets'] })
    },
    meta: { silent: true },
  })
}

export function useDeleteCombined() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.DELETE('/api/v1/datasets/{dataset_id}', { params: { path: { dataset_id: id } } }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['datasets'] }),
    meta: { silent: true },
  })
}
