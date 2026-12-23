import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { api, unwrap } from './client'
import { type ExportFormat, saveBlob } from './exports'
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

/** Cuadro de uso de la aplicación y fecha de sus datos. */
export function useAuditUsage() {
  return useQuery({
    queryKey: ['audit', 'usage'],
    queryFn: async () => unwrap(await api.GET('/api/v1/audit/usage')),
  })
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

/** Descarga los eventos que cumplen los filtros (sin paginar). */
export function useExportAudit() {
  return useMutation({
    mutationFn: async ({
      filters,
      format,
    }: {
      filters: Omit<AuditFilters, 'offset' | 'limit'>
      format: ExportFormat
    }) => {
      const { data, response } = await api.GET('/api/v1/audit/events/export', {
        params: {
          query: {
            ...filters,
            username: filters.username || undefined,
            action: filters.action?.length ? filters.action : undefined,
            format,
            csv_delimiter: format === 'csv' ? ';' : ',',
          },
        },
        parseAs: 'blob',
      })
      const name =
        response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ??
        `auditoria.${format}`
      saveBlob(data as unknown as Blob, name)
      return { name, truncated: response.headers.get('X-Truncated') === 'true' }
    },
  })
}
