import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Role = components['schemas']['RoleOut']
export type RoleDetail = components['schemas']['RoleDetail']
export type RoleCreate = components['schemas']['RoleCreate']
export type RoleUpdate = components['schemas']['RoleUpdate']
export type ObjectType = components['schemas']['ObjectType']
export type ObjectPermission = components['schemas']['ObjectPermission']

const rolesKey = ['roles'] as const

export function useRoles({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: rolesKey,
    queryFn: async () => unwrap(await api.GET('/api/v1/roles')),
    enabled,
  })
}

export function useRole(id: number | null) {
  return useQuery({
    queryKey: [...rolesKey, id],
    queryFn: async () =>
      unwrap(await api.GET('/api/v1/roles/{role_id}', { params: { path: { role_id: id! } } })),
    enabled: id !== null,
  })
}

export function useRoleCatalog() {
  return useQuery({
    queryKey: [...rolesKey, 'catalog'],
    queryFn: async () => unwrap(await api.GET('/api/v1/roles/catalog')),
    staleTime: Infinity,
  })
}

/** Los cambios de roles afectan también a los usuarios (nombres de rol en la lista). */
function useInvalidate() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: rolesKey }),
      queryClient.invalidateQueries({ queryKey: ['users'] }),
      queryClient.invalidateQueries({ queryKey: ['me'] }),
    ])
}

export function useCreateRole() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async (body: RoleCreate) => unwrap(await api.POST('/api/v1/roles', { body })),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useUpdateRole() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async ({ id, ...body }: RoleUpdate & { id: number }) =>
      unwrap(
        await api.PATCH('/api/v1/roles/{role_id}', { params: { path: { role_id: id } }, body }),
      ),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useDeleteRole() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async (id: number) => {
      unwrap(await api.DELETE('/api/v1/roles/{role_id}', { params: { path: { role_id: id } } }))
    },
    onSuccess: invalidate,
  })
}

export function useSetGrant() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async (grant: {
      roleId: number
      objectType: ObjectType
      objectId: number
      permissions: ObjectPermission[]
    }) =>
      unwrap(
        await api.PUT('/api/v1/roles/{role_id}/grants/{object_type}/{object_id}', {
          params: {
            path: {
              role_id: grant.roleId,
              object_type: grant.objectType,
              object_id: grant.objectId,
            },
          },
          body: { permissions: grant.permissions },
        }),
      ),
    onSuccess: invalidate,
  })
}
