import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type ExportOut = components['schemas']['ExportOut']
export type ExportRequest = components['schemas']['ExportRequest']
export type ExportFormat = components['schemas']['ExportFormat']
export type DatasetQuery = components['schemas']['DatasetQuery']
/** Consulta sobre un dataset tal como se envía (los campos con valor por defecto son opcionales). */
export type DatasetQueryInput = Partial<DatasetQuery>
export type DatasetResult = components['schemas']['DatasetResultOut']

const key = ['exports'] as const
/** Ids de las exportaciones asíncronas pedidas en esta sesión que aún no han terminado. */
export const pendingExportsKey = [...key, 'pending'] as const
const POLL_MS = 2000

export function isPending(e: ExportOut) {
  return e.status === 'queued' || e.status === 'running'
}

export function exportFileUrl(id: number) {
  return `/api/v1/exports/${id}/file`
}

export function addPendingExport(queryClient: QueryClient, id: number) {
  queryClient.setQueryData<number[]>(pendingExportsKey, (old = []) => [...old, id])
}

export function useExports({ enabled = true, poll = false } = {}) {
  return useQuery({
    queryKey: [...key, 'list'],
    queryFn: async () => unwrap(await api.GET('/api/v1/exports')),
    enabled,
    refetchInterval: (query) => (poll || query.state.data?.some(isPending) ? POLL_MS : false),
    meta: { silent: true },
  })
}

export function useDeleteExport() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.DELETE('/api/v1/exports/{export_id}', { params: { path: { export_id: id } } }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [...key, 'list'] }),
  })
}

/** Guarda un fichero recibido en el navegador. */
export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}

function fileNameFrom(disposition: string | null, fallback: string) {
  const match = disposition?.match(/filename="([^"]+)"/)
  return match?.[1] ?? fallback
}

export type DownloadResult = { kind: 'file'; name: string } | { kind: 'queued'; export: ExportOut }

/** Descarga un dataset: el fichero al momento o, si es grande, una exportación en cola. */
export function useDownloadDataset() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      datasetId,
      body,
      snapshotId = null,
    }: {
      datasetId: number
      body: ExportRequest
      snapshotId?: number | null
    }): Promise<DownloadResult> => {
      const { data, response } = await api.POST('/api/v1/datasets/{dataset_id}/export', {
        params: {
          path: { dataset_id: datasetId },
          query: snapshotId === null ? {} : { snapshot_id: snapshotId },
        },
        body,
        parseAs: 'blob',
      })
      const blob = data as unknown as Blob
      if (response.status === 202) {
        const queued = JSON.parse(await blob.text()) as ExportOut
        addPendingExport(queryClient, queued.id)
        await queryClient.invalidateQueries({ queryKey: [...key, 'list'] })
        return { kind: 'queued', export: queued }
      }
      const name = fileNameFrom(response.headers.get('Content-Disposition'), `datos.${body.format}`)
      saveBlob(blob, name)
      return { kind: 'file', name }
    },
    meta: { silent: true },
  })
}

/** Primeras filas del último snapshot de un dataset. */
/** Filas de un dataset: del último snapshot o, con ``snapshotId``, de uno anterior. */
export function useDatasetRows(
  datasetId: number | null,
  body: DatasetQueryInput,
  snapshotId: number | null = null,
) {
  return useQuery({
    queryKey: ['datasets', datasetId, 'rows', body, snapshotId],
    queryFn: async () =>
      unwrap(
        await api.POST('/api/v1/datasets/{dataset_id}/query', {
          params: {
            path: { dataset_id: datasetId! },
            query: snapshotId === null ? {} : { snapshot_id: snapshotId },
          },
          body: body as DatasetQuery,
        }),
      ),
    enabled: datasetId !== null,
    retry: false,
    meta: { silent: true },
  })
}
