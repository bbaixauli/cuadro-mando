import { useQuery } from '@tanstack/react-query'
import { api, unwrap } from './client'

export const queryKeys = {
  info: ['info'] as const,
}

export function useInfo() {
  return useQuery({
    queryKey: queryKeys.info,
    queryFn: async () => unwrap(await api.GET('/api/v1/info')),
    staleTime: Infinity,
  })
}
