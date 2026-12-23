import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type ObjectType = components['schemas']['ObjectType']
export type Sharing = components['schemas']['Sharing']

const key = (objectType: ObjectType, objectId: number) => ['sharing', objectType, objectId] as const

/** Con qué roles está compartido un objeto (solo para quien puede editarlo). */
export function useSharing(objectType: ObjectType, objectId: number, enabled = true) {
  return useQuery({
    queryKey: key(objectType, objectId),
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/sharing/{object_type}/{object_id}', {
          params: { path: { object_type: objectType, object_id: objectId } },
        }),
      ),
    enabled,
  })
}

export function useShare(objectType: ObjectType, objectId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      roleId,
      permissions,
    }: {
      roleId: number
      permissions: components['schemas']['ObjectPermission'][]
    }) =>
      unwrap(
        await api.PUT('/api/v1/sharing/{object_type}/{object_id}/roles/{role_id}', {
          params: { path: { object_type: objectType, object_id: objectId, role_id: roleId } },
          body: { permissions },
        }),
      ),
    onSuccess: (sharing) => queryClient.setQueryData(key(objectType, objectId), sharing),
    meta: { silent: true },
  })
}
