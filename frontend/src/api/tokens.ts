import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Token = components['schemas']['TokenOut']
export type TokenCreated = components['schemas']['TokenCreated']
export type TokenCreate = components['schemas']['TokenCreate']
export type TokenScope = components['schemas']['TokenScope']

/** Propietario de los tokens: el usuario actual o un usuario concreto (administración). */
export type TokenOwner = 'me' | number

const tokensKey = (owner: TokenOwner) => ['tokens', owner] as const

export function useTokens(owner: TokenOwner) {
  return useQuery({
    queryKey: tokensKey(owner),
    queryFn: async () =>
      owner === 'me'
        ? unwrap(await api.GET('/api/v1/tokens'))
        : unwrap(
            await api.GET('/api/v1/users/{user_id}/tokens', {
              params: { path: { user_id: owner } },
            }),
          ),
  })
}

export function useCreateToken(owner: TokenOwner) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: TokenCreate) =>
      owner === 'me'
        ? unwrap(await api.POST('/api/v1/tokens', { body }))
        : unwrap(
            await api.POST('/api/v1/users/{user_id}/tokens', {
              params: { path: { user_id: owner } },
              body,
            }),
          ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: tokensKey(owner) }),
    meta: { silent: true },
  })
}

export function useRevokeToken(owner: TokenOwner) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (tokenId: number) => {
      if (owner === 'me') {
        unwrap(
          await api.DELETE('/api/v1/tokens/{token_id}', {
            params: { path: { token_id: tokenId } },
          }),
        )
      } else {
        unwrap(
          await api.DELETE('/api/v1/users/{user_id}/tokens/{token_id}', {
            params: { path: { user_id: owner, token_id: tokenId } },
          }),
        )
      }
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: tokensKey(owner) }),
  })
}
