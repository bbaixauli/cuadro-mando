import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type HomeSettings = components['schemas']['HomeSettingsOut']
export type HomeSettingsIn = components['schemas']['HomeSettingsIn']
export type FeaturedOut = components['schemas']['FeaturedOut']

const KEY = ['home-settings'] as const

/** Bienvenida y destacados del inicio (Administración → Apariencia). */
export function useHomeSettings() {
  return useQuery({
    queryKey: KEY,
    queryFn: async () => unwrap(await api.GET('/api/v1/home-settings')),
  })
}

export function useSaveHomeSettings() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: HomeSettingsIn) =>
      unwrap(await api.PUT('/api/v1/home-settings', { body })),
    onSuccess: async (saved) => {
      queryClient.setQueryData(KEY, saved)
      await queryClient.invalidateQueries({ queryKey: ['home'] })
    },
  })
}
