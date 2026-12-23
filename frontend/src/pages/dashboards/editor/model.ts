/**
 * Operaciones del editor sobre la especificación de un cuadro de mando (funciones puras) y las
 * comprobaciones que el servidor hará al guardar, para avisar antes.
 */

import type { DashboardComponent, DashboardSpec, GlobalFilter } from '../../../api/dashboards'
import type { Dataset } from '../../../api/datasets'

export type ComponentType = DashboardComponent['type']
export type ComponentData = NonNullable<DashboardComponent['data']>
export type Measure = ComponentData['measures'][number]

export const GRID_COLUMNS = 12
export const MAX_COMPONENTS = 60

export const COMPONENT_TYPES: ComponentType[] = [
  'kpi',
  'line',
  'bar',
  'area',
  'pie',
  'table',
  'pivot',
  'text',
]

/** Tamaño inicial de cada tipo (columnas × filas). */
const SIZES: Record<ComponentType, [number, number]> = {
  kpi: [3, 3],
  text: [4, 3],
  line: [6, 6],
  bar: [6, 6],
  area: [6, 6],
  pie: [4, 6],
  table: [6, 5],
  pivot: [6, 5],
}

/** Dimensiones admitidas por tipo [mínimo, máximo]. */
export const DIMENSIONS: Record<Exclude<ComponentType, 'text'>, [number, number]> = {
  kpi: [0, 1],
  line: [1, 2],
  bar: [1, 2],
  area: [1, 2],
  pie: [1, 1],
  table: [0, 5],
  pivot: [2, 5],
}

/** Sin dataset elegido todavía. */
export const NO_DATASET = 0

export function emptyData(datasetId = NO_DATASET): ComponentData {
  return {
    dataset_id: datasetId,
    dimensions: [],
    measures: [{ func: 'count', column: null, label: null, format: null }],
    columns: [],
    filters: [],
    sort: [],
    limit: 1000,
  }
}

function nextId(spec: DashboardSpec, type: ComponentType): string {
  const ids = new Set(spec.components.map((c) => c.id))
  let n = 1
  while (ids.has(`${type}-${n}`)) n++
  return `${type}-${n}`
}

/** Primera fila libre bajo los componentes existentes. */
function bottom(spec: DashboardSpec): number {
  return spec.components.reduce((y, c) => Math.max(y, c.position.y + c.position.h), 0)
}

export function addComponent(
  spec: DashboardSpec,
  type: ComponentType,
  datasetId = NO_DATASET,
): { spec: DashboardSpec; id: string } {
  const id = nextId(spec, type)
  const [w, h] = SIZES[type]
  const component: DashboardComponent = {
    id,
    type,
    title: null,
    position: { x: 0, y: bottom(spec), w, h },
    data: type === 'text' ? null : emptyData(datasetId),
    text: type === 'text' ? '' : null,
    options: {},
  }
  return { spec: { ...spec, components: [...spec.components, component] }, id }
}

export function duplicateComponent(
  spec: DashboardSpec,
  id: string,
): { spec: DashboardSpec; id: string } | null {
  const source = spec.components.find((c) => c.id === id)
  if (!source) return null
  const copyId = nextId(spec, source.type)
  const copy: DashboardComponent = {
    ...structuredClone(source),
    id: copyId,
    position: { ...source.position, y: bottom(spec) },
  }
  return { spec: { ...spec, components: [...spec.components, copy] }, id: copyId }
}

/**
 * Cambia un componente. Si deja de tener datos o cambia de dataset, los filtros dejan de
 * apuntarle: sus columnas ya no valen.
 */
export function updateComponent(
  spec: DashboardSpec,
  id: string,
  update: (component: DashboardComponent) => DashboardComponent,
): DashboardSpec {
  const before = spec.components.find((c) => c.id === id)
  const components = spec.components.map((c) => (c.id === id ? update(c) : c))
  const after = components.find((c) => c.id === id)
  const next = { ...spec, components }
  if (before && after && before.data?.dataset_id !== after.data?.dataset_id) {
    return { ...next, filters: dropTargets(next.filters, id) }
  }
  return next
}

function dropTargets(filters: GlobalFilter[], componentId: string): GlobalFilter[] {
  return filters.map((f) =>
    f.targets.some((t) => t.component_id === componentId)
      ? { ...f, targets: f.targets.filter((t) => t.component_id !== componentId) }
      : f,
  )
}

/** Cambia el tipo conservando lo que tenga sentido (dataset y medidas). */
export function changeType(component: DashboardComponent, type: ComponentType): DashboardComponent {
  if (type === component.type) return component
  if (type === 'text') return { ...component, type, data: null, text: component.text ?? '' }
  const data = component.data ?? emptyData()
  const [, maxDims] = DIMENSIONS[type]
  return {
    ...component,
    type,
    text: null,
    data: {
      ...data,
      dimensions: data.dimensions.slice(0, maxDims),
      measures: type !== 'table' && !data.measures.length ? emptyData().measures : data.measures,
      columns: type === 'table' ? data.columns : [],
    },
  }
}

/** Quita un componente y los destinos de filtros que apuntaban a él. */
export function removeComponent(spec: DashboardSpec, id: string): DashboardSpec {
  return {
    ...spec,
    components: spec.components.filter((c) => c.id !== id),
    filters: dropTargets(spec.filters, id),
  }
}

export interface LayoutItem {
  i: string
  x: number
  y: number
  w: number
  h: number
}

/** Aplica las posiciones de la rejilla; devuelve la misma especificación si nada cambia. */
export function applyLayout(spec: DashboardSpec, layout: readonly LayoutItem[]): DashboardSpec {
  const byId = new Map(layout.map((l) => [l.i, l]))
  let changed = false
  const components = spec.components.map((c) => {
    const l = byId.get(c.id)
    if (!l) return c
    const { x, y, w, h } = c.position
    if (l.x === x && l.y === y && l.w === w && l.h === h) return c
    changed = true
    return { ...c, position: { x: l.x, y: l.y, w: l.w, h: l.h } }
  })
  return changed ? { ...spec, components } : spec
}

export type Issue =
  | 'dataset'
  | 'measures'
  | 'dimensionsMin'
  | 'dimensionsMax'
  | 'measureColumn'
  | 'columnsAndMeasures'

/** Problemas que impedirían guardar el componente (las mismas reglas que el servidor). */
export function componentIssues(component: DashboardComponent): Issue[] {
  if (component.type === 'text') return []
  const data = component.data
  if (!data || data.dataset_id === NO_DATASET) return ['dataset']
  const issues: Issue[] = []
  const [minDims, maxDims] = DIMENSIONS[component.type]
  if (component.type !== 'table' && !data.measures.length) issues.push('measures')
  if (data.dimensions.length < minDims) issues.push('dimensionsMin')
  if (data.dimensions.length > maxDims) issues.push('dimensionsMax')
  if (data.measures.some((m) => !m.column && m.func !== 'count')) issues.push('measureColumn')
  if (data.columns.length && data.measures.length) issues.push('columnsAndMeasures')
  return issues
}

export function specIssues(spec: DashboardSpec): Map<string, Issue[]> {
  const result = new Map<string, Issue[]>()
  for (const component of spec.components) {
    const issues = componentIssues(component)
    if (issues.length) result.set(component.id, issues)
  }
  return result
}

/** Las medidas se llaman `m0`, `m1`… en los resultados. */
export function measureAlias(index: number): string {
  return `m${index}`
}

// --- Filtros globales -------------------------------------------------------------------------

export type FilterType = GlobalFilter['type']
export const FILTER_TYPES: FilterType[] = ['date_range', 'values', 'number_range']
export const MAX_FILTERS = 20

const DATE_TYPES = new Set(['date', 'datetime'])

/** Columna de un componente a la que conviene enlazar un filtro, si hay una evidente. */
function suggestColumn(
  filter: GlobalFilter,
  component: DashboardComponent,
  datasets: readonly Dataset[],
): string | null {
  const dataset = datasets.find((d) => d.id === component.data?.dataset_id)
  if (!dataset) return null
  if (filter.type === 'date_range') {
    const dates = dataset.columns.filter((c) => DATE_TYPES.has(c.type))
    return dates.length === 1 ? (dates[0]?.name ?? null) : null
  }
  if (filter.type === 'values') {
    const name = filter.source?.column ?? filter.source?.value_column
    return dataset.columns.some((c) => c.name === name) ? (name ?? null) : null
  }
  return null
}

/** Enlaza el filtro con los componentes que aún no lo están y tienen una columna evidente. */
export function suggestTargets(
  spec: DashboardSpec,
  filter: GlobalFilter,
  datasets: readonly Dataset[],
): GlobalFilter {
  const linked = new Set(filter.targets.map((t) => t.component_id))
  const extra = spec.components.flatMap((c) => {
    if (!c.data || linked.has(c.id)) return []
    const column = suggestColumn(filter, c, datasets)
    return column ? [{ component_id: c.id, column }] : []
  })
  return extra.length ? { ...filter, targets: [...filter.targets, ...extra] } : filter
}

export function addFilter(
  spec: DashboardSpec,
  type: FilterType,
  label: string,
  datasets: readonly Dataset[],
): { spec: DashboardSpec; id: string } {
  const ids = new Set(spec.filters.map((f) => f.id))
  let n = 1
  while (ids.has(`filtro-${n}`)) n++
  const id = `filtro-${n}`
  const filter = suggestTargets(spec, { id, label, type, targets: [], source: null }, datasets)
  return { spec: { ...spec, filters: [...spec.filters, filter] }, id }
}

export function updateFilter(
  spec: DashboardSpec,
  id: string,
  update: (filter: GlobalFilter) => GlobalFilter,
): DashboardSpec {
  return { ...spec, filters: spec.filters.map((f) => (f.id === id ? update(f) : f)) }
}

export function removeFilter(spec: DashboardSpec, id: string): DashboardSpec {
  return { ...spec, filters: spec.filters.filter((f) => f.id !== id) }
}

/** Otro tipo: el origen y el valor inicial ya no valen; los destinos se conservan. */
export function changeFilterType(filter: GlobalFilter, type: FilterType): GlobalFilter {
  if (type === filter.type) return filter
  return { ...filter, type, source: null, default: null }
}

/** Enlaza el filtro con una columna del componente, o lo desenlaza (`null`). */
export function setTarget(
  filter: GlobalFilter,
  componentId: string,
  column: string | null,
): GlobalFilter {
  const others = filter.targets.filter((t) => t.component_id !== componentId)
  if (!column) return { ...filter, targets: others }
  // Se conserva el orden de los componentes.
  const index = filter.targets.findIndex((t) => t.component_id === componentId)
  const targets = [...others]
  targets.splice(index < 0 ? targets.length : index, 0, { component_id: componentId, column })
  return { ...filter, targets }
}

export type FilterIssue = 'label' | 'source' | 'targets'

/** Problemas de un filtro: sin nombre, sin origen de valores o sin componentes. */
export function filterIssues(filter: GlobalFilter): FilterIssue[] {
  const issues: FilterIssue[] = []
  if (!filter.label.trim()) issues.push('label')
  const source = filter.source
  if (
    filter.type === 'values' &&
    !(source && ((source.dataset_id && source.column) || (source.table_id && source.value_column)))
  )
    issues.push('source')
  if (!filter.targets.length) issues.push('targets')
  return issues
}

/** Filtros con problemas que impiden guardar (los que no apuntan a nada solo se avisan). */
export function blockingFilterIssues(spec: DashboardSpec): Map<string, FilterIssue[]> {
  const result = new Map<string, FilterIssue[]>()
  for (const f of spec.filters) {
    const issues = filterIssues(f).filter((i) => i !== 'targets')
    if (issues.length) result.set(f.id, issues)
  }
  return result
}
