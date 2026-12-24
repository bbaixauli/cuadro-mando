import { useMutation, useQuery } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type LlmStatus = components['schemas']['LlmStatus']
export type LlmTestResult = components['schemas']['LlmTestResult']

/** Funciones con LLM activadas y casos de uso con modelo (cambia al guardar la configuración). */
export function useLlmStatus() {
  return useQuery({
    queryKey: ['llm', 'status'],
    queryFn: async () => unwrap(await api.GET('/api/v1/llm/status')),
    staleTime: 5 * 60_000,
    retry: false,
    // Sin estado (p. ej. un backend anterior), las funciones con LLM simplemente no aparecen.
    meta: { silent: true },
  })
}

export function useTestLlm() {
  return useMutation({
    mutationFn: async () => unwrap(await api.POST('/api/v1/llm/test')),
  })
}
