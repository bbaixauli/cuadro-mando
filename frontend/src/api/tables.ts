import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type TableSummary = components['schemas']['TableSummary']
export type TableDetail = components['schemas']['TableDetail']
export type TableIn = components['schemas']['TableIn']
export type TableColumn = components['schemas']['TableColumn']
export type TableColumnType = components['schemas']['TableColumnType']
export type TableRow = components['schemas']['RowOut']
export type ImportMode = components['schemas']['ImportMode']
export type ImportResult = components['schemas']['ImportOut']

export const COLUMN_TYPES: TableColumnType[] = [
  'string',
  'integer',
  'number',
  'boolean',
  'date',
  'datetime',
]

/** Error por fila de una importación o redefinición (`detail.errors`). */
export interface RowError {
  row: number
  message: string
}

const key = ['tables'] as const
const path = (id: number) => ({ params: { path: { table_id: id } } })

export function useTables() {
  return useQuery({
    queryKey: [...key, 'list'],
    queryFn: async () => unwrap(await api.GET('/api/v1/tables')),
  })
}

export function useTable(id: number, enabled = true) {
  return useQuery({
    queryKey: [...key, id],
    queryFn: async () => unwrap(await api.GET('/api/v1/tables/{table_id}', path(id))),
    enabled,
  })
}

export function useTableRows(id: number, params: { q?: string; offset: number; limit: number }) {
  return useQuery({
    queryKey: [...key, id, 'rows', params],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/tables/{table_id}/rows', {
          params: { path: { table_id: id }, query: { ...params, q: params.q || undefined } },
        }),
      ),
    placeholderData: keepPreviousData,
  })
}

/** Tras cambiar una tabla: su detalle, sus filas, el listado y los datos de su dataset. */
function useInvalidate(id?: number) {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: id === undefined ? key : [...key, id] }),
      queryClient.invalidateQueries({ queryKey: [...key, 'list'] }),
      queryClient.invalidateQueries({ queryKey: ['datasets'] }),
    ])
}

export function useSaveTable() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, body }: { id?: number; body: TableIn }) =>
      id === undefined
        ? unwrap(await api.POST('/api/v1/tables', { body }))
        : unwrap(await api.PUT('/api/v1/tables/{table_id}', { ...path(id), body })),
    onSuccess: (saved) => {
      queryClient.setQueryData([...key, saved.id], saved)
      return Promise.all([
        queryClient.invalidateQueries({ queryKey: [...key, 'list'] }),
        queryClient.invalidateQueries({ queryKey: [...key, saved.id, 'rows'] }),
        queryClient.invalidateQueries({ queryKey: ['datasets'] }),
      ])
    },
    meta: { silent: true },
  })
}

export function useDeleteTable() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(await api.DELETE('/api/v1/tables/{table_id}', path(id))),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useSaveRow(tableId: number) {
  const invalidate = useInvalidate(tableId)
  return useMutation({
    mutationFn: async ({ id, values }: { id?: number; values: Record<string, unknown> }) =>
      id === undefined
        ? unwrap(
            await api.POST('/api/v1/tables/{table_id}/rows', {
              ...path(tableId),
              body: { values },
            }),
          )
        : unwrap(
            await api.PUT('/api/v1/tables/{table_id}/rows/{row_id}', {
              params: { path: { table_id: tableId, row_id: id } },
              body: { values },
            }),
          ),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useDeleteRow(tableId: number) {
  const invalidate = useInvalidate(tableId)
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.DELETE('/api/v1/tables/{table_id}/rows/{row_id}', {
          params: { path: { table_id: tableId, row_id: id } },
        }),
      ),
    onSuccess: invalidate,
  })
}

export function useImportTable(tableId: number) {
  const invalidate = useInvalidate(tableId)
  return useMutation({
    mutationFn: async ({ file, mode }: { file: File; mode: ImportMode }) =>
      unwrap(
        await api.POST('/api/v1/tables/{table_id}/import', {
          ...path(tableId),
          body: { file: file as unknown as string, mode },
          bodySerializer: () => {
            const form = new FormData()
            form.append('file', file)
            form.append('mode', mode)
            return form
          },
        }),
      ),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}
