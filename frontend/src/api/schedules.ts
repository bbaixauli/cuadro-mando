import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Schedule = components['schemas']['ScheduleOut']
export type ScheduleIn = components['schemas']['ScheduleIn']
export type Snapshot = components['schemas']['RunOut']
export type SnapshotStatus = components['schemas']['SnapshotStatus']
export type RetentionReason = components['schemas']['RetentionReason']

const key = (queryId: number) => ['saved-queries', 'detail', queryId, 'jobs'] as const
/** Clave del historial de ejecuciones (para refrescarlo tras cambiar la retención). */
export const runsKey = (queryId: number) => [...key(queryId), 'runs'] as const
const path = (queryId: number) => ({ params: { path: { query_id: queryId } } })

/** Mientras haya ejecuciones en cola o en curso se refresca el historial. */
const ACTIVE_POLL_MS = 3000

export function isActive(status: SnapshotStatus) {
  return status === 'queued' || status === 'running'
}

export function useSchedule(queryId: number) {
  return useQuery({
    queryKey: [...key(queryId), 'schedule'],
    queryFn: async () =>
      unwrap(await api.GET('/api/v1/queries/{query_id}/schedule', path(queryId))) ?? null,
  })
}

export function useRuns(queryId: number) {
  return useQuery({
    queryKey: [...key(queryId), 'runs'],
    queryFn: async () => unwrap(await api.GET('/api/v1/queries/{query_id}/runs', path(queryId))),
    refetchInterval: (query) =>
      query.state.data?.some((s) => isActive(s.status)) ? ACTIVE_POLL_MS : false,
  })
}

export function useSaveSchedule(queryId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: ScheduleIn) =>
      unwrap(await api.PUT('/api/v1/queries/{query_id}/schedule', { ...path(queryId), body })),
    onSuccess: (saved) => queryClient.setQueryData([...key(queryId), 'schedule'], saved),
    meta: { silent: true },
  })
}

export function useDeleteSchedule(queryId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () =>
      unwrap(await api.DELETE('/api/v1/queries/{query_id}/schedule', path(queryId))),
    onSuccess: () => queryClient.setQueryData([...key(queryId), 'schedule'], null),
  })
}

export function useRunNow(queryId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (values?: Record<string, unknown>) =>
      unwrap(
        await api.POST('/api/v1/queries/{query_id}/run', {
          ...path(queryId),
          body: values ? { values } : undefined,
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [...key(queryId), 'runs'] }),
    meta: { silent: true },
  })
}

export function useCancelRun(queryId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (snapshotId: number) =>
      unwrap(
        await api.POST('/api/v1/queries/{query_id}/runs/{snapshot_id}/cancel', {
          params: { path: { query_id: queryId, snapshot_id: snapshotId } },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [...key(queryId), 'runs'] }),
  })
}
