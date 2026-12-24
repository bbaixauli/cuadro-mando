import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Home = components['schemas']['HomeOut']
export type ObjectRef = components['schemas']['ObjectRef']
export type ScheduledQuery = components['schemas']['ScheduledQueryOut']
export type StatusCheck = components['schemas']['StatusCheckOut']

/** Todo lo de la página de inicio en una llamada; los favoritos se comparten con la estrella. */
export function useHome() {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: ['home'],
    queryFn: async () => {
      const home = unwrap(await api.GET('/api/v1/me/home'))
      queryClient.setQueryData(['favorites'], home.favorites)
      return home
    },
    refetchInterval: 60_000,
  })
}

/** Ruta de cada tipo de objeto. */
export function objectPath(ref: Pick<ObjectRef, 'object_type' | 'object_id'>): string {
  const base = { dashboard: 'cuadros', query: 'consultas', table: 'tablas', dataset: 'combinados' }
  return `/${base[ref.object_type]}/${ref.object_id}`
}
