import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, unwrap } from './client'
import type { components } from './schema'

export type SchemaList = components['schemas']['SchemaList']
export type TableList = components['schemas']['TableList']
export type TableInfo = components['schemas']['TableOut']

const key = (connectionId: number) => ['explorer', connectionId] as const

/**
 * Esquemas y tablas de una conexión. ``refresh()`` vuelve a leerlos de la fuente (sin la caché del
 * servidor) y actualiza los datos en pantalla.
 */
export function useSchemaExplorer(connectionId: number, schema: string | null) {
  const queryClient = useQueryClient()
  const [refreshing, setRefreshing] = useState(false)
  const schemas = useQuery({
    queryKey: [...key(connectionId), 'schemas'],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/connections/{connection_id}/schemas', {
          params: { path: { connection_id: connectionId } },
        }),
      ),
    staleTime: 5 * 60_000,
  })
  const tables = useQuery({
    queryKey: [...key(connectionId), 'tables', schema],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/connections/{connection_id}/schemas/{schema_name}/tables', {
          params: { path: { connection_id: connectionId, schema_name: schema! } },
        }),
      ),
    enabled: schema !== null,
    staleTime: 5 * 60_000,
  })

  const refresh = async () => {
    setRefreshing(true)
    try {
      const path = { connection_id: connectionId }
      const freshSchemas = unwrap(
        await api.GET('/api/v1/connections/{connection_id}/schemas', {
          params: { path, query: { refresh: true } },
        }),
      )
      queryClient.setQueryData([...key(connectionId), 'schemas'], freshSchemas)
      if (schema !== null) {
        const freshTables = unwrap(
          await api.GET('/api/v1/connections/{connection_id}/schemas/{schema_name}/tables', {
            params: { path: { ...path, schema_name: schema }, query: { refresh: true } },
          }),
        )
        queryClient.setQueryData([...key(connectionId), 'tables', schema], freshTables)
      }
    } finally {
      setRefreshing(false)
    }
  }

  return { schemas, tables, refresh, refreshing }
}
