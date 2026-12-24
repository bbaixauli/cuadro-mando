import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Favorite = components['schemas']['FavoriteOut']
export type FavoriteType = Favorite['object_type']

const KEY = ['favorites'] as const

/** Favoritos del usuario que puede ver: los usan la estrella, los filtros y el inicio. */
export function useFavorites() {
  return useQuery({
    queryKey: KEY,
    queryFn: async () => unwrap(await api.GET('/api/v1/favorites')),
    staleTime: 60_000,
  })
}

/** Ids marcados de un tipo (vacío mientras se cargan). */
export function useFavoriteIds(type: FavoriteType): Set<number> {
  const favorites = useFavorites()
  return new Set(
    (favorites.data ?? []).filter((f) => f.object_type === type).map((f) => f.object_id),
  )
}

export function useToggleFavorite() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ type, id, on }: { type: FavoriteType; id: number; on: boolean }) => {
      const params = { params: { path: { object_type: type, object_id: id } } }
      unwrap(
        on
          ? await api.PUT('/api/v1/favorites/{object_type}/{object_id}', params)
          : await api.DELETE('/api/v1/favorites/{object_type}/{object_id}', params),
      )
    },
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: KEY })
      await queryClient.invalidateQueries({ queryKey: ['home'] })
    },
  })
}

/** Filtro «Solo favoritos» de un listado: devuelve los elementos que se muestran. */
export function useFavoriteFilter<T extends { id: number }>(
  type: FavoriteType,
  items: T[] | undefined,
) {
  const ids = useFavoriteIds(type)
  const [only, setOnly] = useState(false)
  const shown = only ? items?.filter((item) => ids.has(item.id)) : items
  return { only, setOnly, shown }
}
