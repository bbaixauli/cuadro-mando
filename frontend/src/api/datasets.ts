import { useQuery } from '@tanstack/react-query'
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
