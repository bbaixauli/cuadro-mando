import { useQuery } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export const queryKeys = {
  info: ['info'] as const,
  health: ['health'] as const,
}

export function useInfo() {
  return useQuery({
    queryKey: queryKeys.info,
    queryFn: async () => unwrap(await api.GET('/api/v1/info')),
    staleTime: Infinity,
  })
}

export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    // /health/ready responde 503 con el detalle de cada dependencia; se trata como dato, no como error.
    queryFn: async () => {
      const response = await fetch('/health/ready')
      return (await response.json()) as components['schemas']['HealthResponse']
    },
    refetchInterval: 30_000,
    meta: { silent: true },
  })
}
