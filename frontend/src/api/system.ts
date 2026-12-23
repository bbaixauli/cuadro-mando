import { useQuery } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type SystemStatus = components['schemas']['SystemStatusOut']
export type SystemSection = components['schemas']['SectionOut']

/** Estado del sistema: se comprueba al abrir la página y al pulsar «Comprobar de nuevo». */
export function useSystemStatus() {
  return useQuery({
    queryKey: ['system', 'status'],
    queryFn: async () => unwrap(await api.GET('/api/v1/system/status')),
    staleTime: 0,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  })
}
