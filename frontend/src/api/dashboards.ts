import {
  keepPreviousData,
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { api, unwrap } from './client'
import { type ExportFormat, saveBlob } from './exports'
import type { components } from './schema'

export type DashboardSummary = components['schemas']['DashboardSummary']
export type DashboardDetail = components['schemas']['DashboardDetail']
export type DashboardSpec = components['schemas']['DashboardSpec']
export type DashboardComponent = components['schemas']['Component']
export type ComponentData = components['schemas']['ComponentDataOut']
export type DashboardUpdate = components['schemas']['DashboardUpdate']
export type GlobalFilter = components['schemas']['GlobalFilter']
export type ValuesSource = components['schemas']['ValuesSource']
export type FilterOptions = components['schemas']['FilterValuesOut']

/** De dónde salen las opciones de un filtro: un filtro guardado o, en el editor, su origen. */
export type OptionsOrigin =
  { dashboardId: number; filterId: string; draft: boolean } | { source: ValuesSource }

export const EMPTY_SPEC: DashboardSpec = { version: 1, row_height: 60, components: [], filters: [] }

const key = ['dashboards'] as const
const path = (id: number) => ({ params: { path: { dashboard_id: id } } })

export function useDashboards() {
  return useQuery({
    queryKey: [...key, 'list'],
    queryFn: async () => unwrap(await api.GET('/api/v1/dashboards')),
  })
}

/** Detalle de un cuadro de mando: el borrador (si se edita) o la versión publicada. */
export function useDashboard(id: number, draft = false) {
  return useQuery({
    queryKey: [...key, id, { draft }],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/dashboards/{dashboard_id}', {
          params: { path: { dashboard_id: id }, query: { draft } },
        }),
      ),
  })
}

/** Consulta de los datos de un componente con los valores de los filtros globales. */
export function componentDataOptions(
  dashboardId: number,
  componentId: string,
  values: Record<string, unknown>,
  {
    draft = false,
    enabled = true,
    refetchInterval = false,
  }: { draft?: boolean; enabled?: boolean; refetchInterval?: number | false } = {},
) {
  return queryOptions({
    queryKey: [...key, dashboardId, 'data', componentId, { draft, values }],
    queryFn: async () =>
      unwrap(
        await api.POST('/api/v1/dashboards/{dashboard_id}/components/{component_id}/data', {
          params: {
            path: { dashboard_id: dashboardId, component_id: componentId },
            query: { draft },
          },
          body: { values },
        }),
      ),
    enabled,
    refetchInterval,
    placeholderData: keepPreviousData,
  })
}

/** Datos de un componente con los valores de los filtros globales. */
export function useComponentData(...args: Parameters<typeof componentDataOptions>) {
  return useQuery(componentDataOptions(...args))
}

/** Vuelve a pedir los datos de todos los componentes de un cuadro. */
export function useRefreshDashboardData(dashboardId: number) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: [...key, dashboardId, 'data'] })
}

/** Descarga los datos de un componente (con los filtros aplicados) en un fichero. */
export function useExportComponent() {
  return useMutation({
    mutationFn: async ({
      dashboardId,
      componentId,
      draft,
      values,
      format,
    }: {
      dashboardId: number
      componentId: string
      draft: boolean
      values: Record<string, unknown>
      format: ExportFormat
    }) => {
      const { data, response } = await api.POST(
        '/api/v1/dashboards/{dashboard_id}/components/{component_id}/export',
        {
          params: {
            path: { dashboard_id: dashboardId, component_id: componentId },
            query: { draft },
          },
          // En español, Excel abre bien el CSV separado por «;».
          body: { values, format, csv_delimiter: format === 'csv' ? ';' : ',' },
          parseAs: 'blob',
        },
      )
      const name =
        response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ??
        `datos.${format}`
      saveBlob(data as unknown as Blob, name)
      return name
    },
  })
}

/** Opciones de un filtro de valores que contienen `q` (con la seguridad de datos aplicada). */
export function useFilterOptions(origin: OptionsOrigin, q: string, enabled = true) {
  return useQuery({
    queryKey: [...key, 'filter-options', origin, q],
    queryFn: async () =>
      'source' in origin
        ? unwrap(
            await api.POST('/api/v1/dashboards/filter-values', {
              body: { source: origin.source, q: q || null },
            }),
          )
        : unwrap(
            await api.GET('/api/v1/dashboards/{dashboard_id}/filters/{filter_id}/values', {
              params: {
                path: { dashboard_id: origin.dashboardId, filter_id: origin.filterId },
                query: { q: q || null, draft: origin.draft },
              },
            }),
          ),
    enabled,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  })
}

function useInvalidate() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: key })
}

export function useCreateDashboard() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async (body: { name: string; description?: string | null; spec?: DashboardSpec }) =>
      unwrap(await api.POST('/api/v1/dashboards', { body: { spec: EMPTY_SPEC, ...body } })),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useDuplicateDashboard() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async ({ id, name }: { id: number; name: string }) =>
      unwrap(
        await api.POST('/api/v1/dashboards/{dashboard_id}/duplicate', {
          ...path(id),
          body: { name },
        }),
      ),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function usePublishDashboard() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async ({ id, publish }: { id: number; publish: boolean }) =>
      publish
        ? unwrap(await api.POST('/api/v1/dashboards/{dashboard_id}/publish', path(id)))
        : unwrap(await api.POST('/api/v1/dashboards/{dashboard_id}/unpublish', path(id))),
    onSuccess: invalidate,
  })
}

export function useDeleteDashboard() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async (id: number) =>
      unwrap(await api.DELETE('/api/v1/dashboards/{dashboard_id}', path(id))),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

/**
 * Datos de un componente aún sin guardar (editor). La clave solo incluye lo que cambia los datos,
 * así que mover o titular el componente no repite la consulta.
 */
export function usePreviewComponent(
  component: DashboardComponent,
  filters: GlobalFilter[],
  values: Record<string, unknown>,
  enabled: boolean,
) {
  const dataKey = { type: component.type, data: component.data, filters, values }
  return useQuery({
    queryKey: [...key, 'preview', dataKey],
    queryFn: async () =>
      unwrap(
        await api.POST('/api/v1/dashboards/preview', {
          body: { component, filters, values },
        }),
      ),
    enabled,
    placeholderData: keepPreviousData,
    meta: { silent: true },
  })
}

export function useSaveDashboard() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, body }: { id: number; body: DashboardUpdate }) =>
      unwrap(await api.PUT('/api/v1/dashboards/{dashboard_id}', { ...path(id), body })),
    onSuccess: (saved) => {
      queryClient.setQueryData([...key, saved.id, { draft: true }], saved)
      return queryClient.invalidateQueries({ queryKey: [...key, 'list'] })
    },
    meta: { silent: true },
  })
}
