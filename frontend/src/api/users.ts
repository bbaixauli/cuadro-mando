import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type UserCreate = components['schemas']['UserCreate']
export type UserUpdate = components['schemas']['UserUpdate']
export type ServiceAccountCreate = components['schemas']['ServiceAccountCreate']

const usersKey = ['users'] as const

export function useUsers(params: { q?: string; offset: number; limit: number }) {
  return useQuery({
    queryKey: [...usersKey, params],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/users', {
          params: { query: { ...params, q: params.q || undefined } },
        }),
      ),
    placeholderData: keepPreviousData,
  })
}

function useInvalidateUsers() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: usersKey })
}

export function useCreateUser() {
  const invalidate = useInvalidateUsers()
  return useMutation({
    mutationFn: async (body: UserCreate) => unwrap(await api.POST('/api/v1/users', { body })),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useUpdateUser() {
  const invalidate = useInvalidateUsers()
  return useMutation({
    mutationFn: async ({ id, ...body }: UserUpdate & { id: number }) =>
      unwrap(
        await api.PATCH('/api/v1/users/{user_id}', { params: { path: { user_id: id } }, body }),
      ),
    onSuccess: invalidate,
  })
}

export function useSetUserPassword() {
  const invalidate = useInvalidateUsers()
  return useMutation({
    mutationFn: async ({
      id,
      ...body
    }: {
      id: number
      password: string
      must_change_password: boolean
    }) => {
      unwrap(
        await api.POST('/api/v1/users/{user_id}/password', {
          params: { path: { user_id: id } },
          body,
        }),
      )
    },
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useUnlockUser() {
  const invalidate = useInvalidateUsers()
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.POST('/api/v1/users/{user_id}/unlock', { params: { path: { user_id: id } } }),
      ),
    onSuccess: invalidate,
  })
}

export function useCreateServiceAccount() {
  const invalidate = useInvalidateUsers()
  return useMutation({
    mutationFn: async (body: ServiceAccountCreate) =>
      unwrap(await api.POST('/api/v1/users/service-accounts', { body })),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}
