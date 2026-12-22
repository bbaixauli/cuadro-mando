import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type AuditEvent = components['schemas']['AuditEventOut']
export type AuditAction = components['schemas']['AuditAction']
export type AuditResult = components['schemas']['AuditResult']
export type AuditObjectType = components['schemas']['AuditObjectType']

export interface AuditFilters {
  username?: string
  action?: AuditAction[]
  result?: AuditResult
  /** Fechas ISO 8601 con zona horaria. */
  since?: string
  until?: string
  offset: number
  limit: number
}

export function useAuditCatalog() {
  return useQuery({
    queryKey: ['audit', 'catalog'],
    queryFn: async () => unwrap(await api.GET('/api/v1/audit/catalog')),
    staleTime: Infinity,
  })
}

export function useAuditEvents(filters: AuditFilters) {
  return useQuery({
    queryKey: ['audit', 'events', filters],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/audit/events', {
          params: {
            query: {
              ...filters,
              username: filters.username || undefined,
              action: filters.action?.length ? filters.action : undefined,
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  })
}
