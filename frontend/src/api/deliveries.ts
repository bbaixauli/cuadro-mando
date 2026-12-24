import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Deliveries = components['schemas']['DeliveriesOut']
export type Delivery = components['schemas']['DeliveryOut']
export type DeliveryIn = components['schemas']['DeliveryIn']
export type DeliveryRun = components['schemas']['DeliveryRunOut']
export type DeliveryStatus = components['schemas']['DeliveryStatus']

const key = (queryId: number) => ['saved-queries', 'detail', queryId, 'deliveries'] as const
const path = (queryId: number) => ({ params: { path: { query_id: queryId } } })

/** Mientras haya entregas en cola o en curso se refresca el historial a menudo. */
const ACTIVE_POLL_MS = 3000
/** Si no, de vez en cuando: las entregas llegan solas tras cada ejecución planificada. */
const IDLE_POLL_MS = 15_000

export function isPending(status: DeliveryStatus) {
  return status === 'queued' || status === 'running'
}

export function useDeliveries(queryId: number) {
  return useQuery({
    queryKey: [...key(queryId), 'list'],
    queryFn: async () =>
      unwrap(await api.GET('/api/v1/queries/{query_id}/deliveries', path(queryId))),
    refetchInterval: IDLE_POLL_MS,
  })
}

export function useDeliveryRuns(queryId: number) {
  return useQuery({
    queryKey: [...key(queryId), 'runs'],
    queryFn: async () =>
      unwrap(await api.GET('/api/v1/queries/{query_id}/deliveries/runs', path(queryId))),
    refetchInterval: (query) =>
      query.state.data?.some((r) => isPending(r.status)) ? ACTIVE_POLL_MS : IDLE_POLL_MS,
  })
}

export function useSaveDelivery(queryId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, body }: { id: number | null; body: DeliveryIn }) =>
      unwrap(
        id === null
          ? await api.POST('/api/v1/queries/{query_id}/deliveries', { ...path(queryId), body })
          : await api.PUT('/api/v1/queries/{query_id}/deliveries/{delivery_id}', {
              params: { path: { query_id: queryId, delivery_id: id } },
              body,
            }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key(queryId) }),
    meta: { silent: true },
  })
}

export function useDeleteDelivery(queryId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(
        await api.DELETE('/api/v1/queries/{query_id}/deliveries/{delivery_id}', {
          params: { path: { query_id: queryId, delivery_id: id } },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key(queryId) }),
  })
}

/** Repite una entrega terminada con el mismo resultado (crea una entrega nueva «en cola»). */
export function useResendRun(queryId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (runId: number) =>
      unwrap(
        await api.POST('/api/v1/queries/{query_id}/deliveries/runs/{run_id}/resend', {
          params: { path: { query_id: queryId, run_id: runId } },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key(queryId) }),
  })
}

export function useRevokeLink(queryId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (runId: number) =>
      unwrap(
        await api.DELETE('/api/v1/queries/{query_id}/deliveries/runs/{run_id}/link', {
          params: { path: { query_id: queryId, run_id: runId } },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key(queryId) }),
  })
}
