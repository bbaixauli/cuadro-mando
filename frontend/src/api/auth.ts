import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import { ApiError } from './errors'
import type { components } from './schema'
import { stopViewAs, useViewAs } from './viewAs'

export type User = components['schemas']['UserOut']
export type Me = components['schemas']['MeResponse']
export type Permission = components['schemas']['Permission']

export const meKey = ['me'] as const

/** Usuario actual, o `null` si no hay sesión. */
export function useMe() {
  return useQuery({
    queryKey: meKey,
    queryFn: async (): Promise<Me | null> => {
      try {
        return unwrap(await api.GET('/api/v1/auth/me'))
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null
        throw error
      }
    },
    staleTime: 5 * 60_000,
    retry: false,
    meta: { silent: true },
  })
}

/** Permisos globales efectivos: los del usuario que se está viendo en modo «ver como». */
export function usePermissions(): Permission[] | undefined {
  const me = useMe()
  const viewAs = useViewAs()
  return viewAs ? viewAs.permissions : me.data?.permissions
}

/** Devuelve una función que indica si el usuario actual tiene un permiso global. */
export function useCan() {
  const permissions = usePermissions()
  return (permission: Permission) => permissions?.includes(permission) ?? false
}

export function useLogin() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: { username: string; password: string }) =>
      unwrap(await api.POST('/api/v1/auth/login', { body })),
    onSuccess: (me) => {
      queryClient.clear()
      queryClient.setQueryData(meKey, me)
    },
    meta: { silent: true }, // el formulario muestra el error
  })
}

export function useLogout() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () => {
      await api.POST('/api/v1/auth/logout')
    },
    onSettled: () => {
      stopViewAs()
      queryClient.clear()
      queryClient.setQueryData(meKey, null)
    },
  })
}

export function useChangePassword() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: { current_password: string; new_password: string }) => {
      unwrap(await api.POST('/api/v1/auth/password', { body }))
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: meKey }),
    meta: { silent: true },
  })
}
