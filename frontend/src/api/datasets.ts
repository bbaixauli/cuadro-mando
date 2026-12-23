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
