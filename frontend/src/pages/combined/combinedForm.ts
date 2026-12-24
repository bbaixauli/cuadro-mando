import type { CombinedDefinition, Dataset } from '../../api/datasets'

/** Como en el servidor: empieza por letra; minúsculas, números y _; hasta 30. */
export const ALIAS_RE = /^[a-z][a-z0-9_]{0,29}$/
export const MAX_SOURCES = 6

export type JoinType = 'inner' | 'left'

export interface ConditionState {
  /** Clave del componente anterior. */
  source: string
  column: string
  /** Columna de este componente. */
  otherColumn: string
}

export interface ColumnState {
  column: string
  name: string
  include: boolean
}

export interface SourceState {
  /** Identificador estable en el formulario (el alias puede cambiar). */
  key: string
  alias: string
  datasetId: number | null
  join: JoinType
  on: ConditionState[]
  columns: ColumnState[]
}

export interface CombinedForm {
  name: string
  description: string
  sources: SourceState[]
}

export type Problem =
  | { code: 'name' }
  | { code: 'dataset'; alias: string }
  | { code: 'alias'; alias: string }
  | { code: 'aliasRepeated'; alias: string }
  | { code: 'conditions'; alias: string }
  | { code: 'incomplete'; alias: string }
  | { code: 'noColumns' }
  | { code: 'emptyName' }
  | { code: 'nameRepeated'; name: string }

let counter = 0
function newKey() {
  counter += 1
  return `s${counter}`
}

export function newSource(sources: SourceState[] = []): SourceState {
  return {
    key: newKey(),
    alias: uniqueAlias(`t${sources.length + 1}`, sources),
    datasetId: null,
    join: 'left',
    on: [],
    columns: [],
  }
}

export function emptyForm(): CombinedForm {
  const first = newSource()
  return { name: '', description: '', sources: [first, newSource([first])] }
}

/** Alias a partir del nombre del dataset: «Ventas 2026» → «ventas_2026». */
export function slug(name: string): string {
  const base = name
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 30)
  if (!base) return 't'
  return /^[a-z]/.test(base) ? base : `t_${base}`.slice(0, 30)
}

function uniqueAlias(base: string, sources: SourceState[], except?: string) {
  const taken = new Set(sources.filter((s) => s.key !== except).map((s) => s.alias))
  if (!taken.has(base)) return base
  for (let i = 2; ; i++) {
    const candidate = `${base.slice(0, 27)}_${i}`
    if (!taken.has(candidate)) return candidate
  }
}

/** Nombres de las columnas incluidas, salvo las del componente ``except``. */
function takenNames(sources: SourceState[], except?: string) {
  return new Set(
    sources
      .filter((s) => s.key !== except)
      .flatMap((s) => s.columns.filter((c) => c.include).map((c) => c.name)),
  )
}

/** Primer nombre libre: el de la columna, luego con el alias y luego numerado. */
export function uniqueName(column: string, alias: string, taken: Set<string>): string {
  if (!taken.has(column)) return column
  const withAlias = `${alias}_${column}`
  if (!taken.has(withAlias)) return withAlias
  for (let i = 2; ; i++) {
    const candidate = `${withAlias}_${i}`
    if (!taken.has(candidate)) return candidate
  }
}

/**
 * Elige el dataset de un componente: le pone un alias a partir de su nombre e incluye todas sus
 * columnas (las que coinciden con otras, con el alias delante). Las condiciones que nombraban
 * columnas suyas se vacían.
 */
export function chooseDataset(
  form: CombinedForm,
  key: string,
  dataset: Pick<Dataset, 'id' | 'name' | 'columns'>,
): CombinedForm {
  const alias = uniqueAlias(slug(dataset.name), form.sources, key)
  const taken = takenNames(form.sources, key)
  const columns = dataset.columns.map((c) => {
    const name = uniqueName(c.name, alias, taken)
    taken.add(name)
    return { column: c.name, name, include: true }
  })
  return {
    ...form,
    sources: form.sources.map((s) =>
      s.key === key
        ? {
            ...s,
            alias,
            datasetId: dataset.id,
            columns,
            on: s.on.map((c) => ({ ...c, otherColumn: '' })),
          }
        : { ...s, on: s.on.map((c) => (c.source === key ? { ...c, column: '' } : c)) },
    ),
  }
}

export function updateSource(
  form: CombinedForm,
  key: string,
  change: Partial<SourceState>,
): CombinedForm {
  return { ...form, sources: form.sources.map((s) => (s.key === key ? { ...s, ...change } : s)) }
}

/** Quita un componente y las condiciones de los demás que lo nombraban. */
export function removeSource(form: CombinedForm, key: string): CombinedForm {
  return {
    ...form,
    sources: form.sources
      .filter((s) => s.key !== key)
      .map((s) => ({ ...s, on: s.on.filter((c) => c.source !== key) })),
  }
}

export function toDefinition(form: CombinedForm): CombinedDefinition {
  const alias = new Map(form.sources.map((s) => [s.key, s.alias]))
  return {
    sources: form.sources.map((s, i) =>
      i === 0
        ? { alias: s.alias, dataset_id: s.datasetId ?? 0 }
        : {
            alias: s.alias,
            dataset_id: s.datasetId ?? 0,
            join: s.join,
            on: s.on.map((c) => ({
              source: alias.get(c.source) ?? c.source,
              column: c.column,
              other_column: c.otherColumn,
            })),
          },
    ),
    columns: form.sources.flatMap((s) =>
      s.columns
        .filter((c) => c.include)
        .map((c) => ({ source: s.alias, column: c.column, name: c.name })),
    ),
  }
}

/** El formulario de una definición guardada (con las columnas actuales de cada dataset). */
export function fromDefinition(
  name: string,
  description: string | null | undefined,
  definition: CombinedDefinition,
  datasets: Pick<Dataset, 'id' | 'columns'>[],
): CombinedForm {
  const keys = new Map(definition.sources.map((s) => [s.alias, newKey()]))
  return {
    name,
    description: description ?? '',
    sources: definition.sources.map((s) => {
      const chosen = new Map(
        definition.columns.filter((c) => c.source === s.alias).map((c) => [c.column, c.name]),
      )
      const available = datasets.find((d) => d.id === s.dataset_id)?.columns.map((c) => c.name)
      const names = available ?? [...chosen.keys()]
      // Las elegidas que ya no están en el dataset se conservan para que se vea el problema.
      const all = [...names, ...[...chosen.keys()].filter((c) => !names.includes(c))]
      return {
        key: keys.get(s.alias)!,
        alias: s.alias,
        datasetId: s.dataset_id,
        join: s.join ?? 'left',
        on: (s.on ?? []).map((c) => ({
          source: keys.get(c.source) ?? c.source,
          column: c.column,
          otherColumn: c.other_column,
        })),
        columns: all.map((c) => ({
          column: c,
          name: chosen.get(c) ?? c,
          include: chosen.has(c),
        })),
      }
    }),
  }
}

/** Lo que falta o sobra para poder guardar (el servidor lo vuelve a comprobar). */
export function problems(form: CombinedForm): Problem[] {
  const found: Problem[] = []
  if (!form.name.trim()) found.push({ code: 'name' })
  const aliases = new Set<string>()
  form.sources.forEach((s, i) => {
    if (!ALIAS_RE.test(s.alias)) found.push({ code: 'alias', alias: s.alias })
    else if (aliases.has(s.alias)) found.push({ code: 'aliasRepeated', alias: s.alias })
    aliases.add(s.alias)
    if (s.datasetId === null) found.push({ code: 'dataset', alias: s.alias })
    if (i > 0 && s.on.length === 0) found.push({ code: 'conditions', alias: s.alias })
    if (s.on.some((c) => !c.source || !c.column || !c.otherColumn))
      found.push({ code: 'incomplete', alias: s.alias })
  })
  const names = form.sources.flatMap((s) => s.columns.filter((c) => c.include).map((c) => c.name))
  if (names.length === 0) found.push({ code: 'noColumns' })
  const seen = new Set<string>()
  if (names.some((n) => !n.trim())) found.push({ code: 'emptyName' })
  for (const name of names) {
    if (seen.has(name)) found.push({ code: 'nameRepeated', name })
    seen.add(name)
  }
  return found
}
