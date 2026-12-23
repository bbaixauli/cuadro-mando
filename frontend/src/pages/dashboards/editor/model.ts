/**
 * Operaciones del editor sobre la especificación de un cuadro de mando (funciones puras) y las
 * comprobaciones que el servidor hará al guardar, para avisar antes.
 */

import type { DashboardComponent, DashboardSpec } from '../../../api/dashboards'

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

export function updateComponent(
  spec: DashboardSpec,
  id: string,
  update: (component: DashboardComponent) => DashboardComponent,
): DashboardSpec {
  return {
    ...spec,
    components: spec.components.map((c) => (c.id === id ? update(c) : c)),
  }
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
    filters: spec.filters.map((f) => ({
      ...f,
      targets: f.targets.filter((t) => t.component_id !== id),
    })),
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
