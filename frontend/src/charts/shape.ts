/**
 * Del resultado de un componente (columnas y filas: dimensiones seguidas de medidas `m0`, `m1`…)
 * a las estructuras de cada visualización: series por categoría, porciones, tabla dinámica y KPI.
 */

import { formatMonth, formatValue, toNumber } from './format'
import { MAX_SERIES } from './palette'

export interface ResultColumn {
  name: string
  type: string
  label?: string | null
  format?: string | null
}

export interface ChartResult {
  columns: ResultColumn[]
  rows: unknown[][]
}

export const OTHER = 'Otros'
/** Porciones con nombre en una tarta; el resto, en «Otros». */
export const MAX_SLICES = 6

export function columnLabel(column: ResultColumn): string {
  return column.label || column.name
}

interface Located {
  i: number
  column: ResultColumn
}

function locate(result: ChartResult, name: string | undefined): Located {
  const i = result.columns.findIndex((c) => c.name === name)
  const column = result.columns[i]
  if (!column) throw new Error(`Falta la columna ${name ?? ''}`)
  return { i, column }
}

function measures(result: ChartResult, count: number): Located[] {
  return Array.from({ length: count }, (_, i) => locate(result, `m${i}`))
}

/** Texto con el que se identifica un valor de dimensión (categoría o nombre de serie). */
export function categoryText(value: unknown, column: ResultColumn): string {
  return formatValue(value, column.format, column.type)
}

/**
 * Cómo se nombran los valores de una dimensión: con su formato o, si es una fecha sin formato y
 * todas caen en día 1 (datos mensuales), como mes y año.
 */
function labeler(result: ChartResult, { i, column }: Located): (value: unknown) => string {
  const monthly =
    column.type === 'date' &&
    !column.format &&
    result.rows.length > 0 &&
    result.rows.every((row) => row[i] === null || /^\d{4}-\d{2}-01/.test(String(row[i])))
  return monthly
    ? (value) => (value === null ? categoryText(value, column) : formatMonth(value))
    : (value) => categoryText(value, column)
}

/** Valores distintos de una columna en el orden en que aparecen, con su posición. */
function distinct(result: ChartResult, located: Located) {
  const { i } = located
  const label = labeler(result, located)
  const keys: string[] = []
  const position = new Map<string, number>()
  for (const row of result.rows) {
    const key = label(row[i])
    if (!position.has(key)) {
      position.set(key, keys.length)
      keys.push(key)
    }
  }
  const at = (row: unknown[]) => position.get(label(row[i])) ?? 0
  return { keys, at, label }
}

function sum(values: (number | null | undefined)[]): number | null {
  const present = values.filter((v): v is number => typeof v === 'number')
  return present.length ? present.reduce((a, b) => a + b, 0) : null
}

export interface Series {
  /** Nombre visible (y clave del color). */
  name: string
  values: (number | null)[]
  /** Agrupa las series que no caben («Otros»). */
  other?: boolean
}

export interface CategorySeries {
  categoryColumn: ResultColumn
  /** Columna de la medida (formato de los valores). */
  valueColumn: ResultColumn
  categories: string[]
  series: Series[]
  /** Se han quitado series que no se podían sumar en «Otros». */
  truncated: boolean
}

/**
 * Series por categoría. Con una dimensión, una serie por medida; con dos, la segunda dimensión
 * da las series de la primera medida. Si hay más series que colores, las de menor total se
 * agrupan en «Otros» (sumando, si la medida es aditiva) o se quitan.
 */
export function categorySeries(
  result: ChartResult,
  dimensions: string[],
  measureCount: number,
  { additive = true, measureLabels = [] as string[] } = {},
): CategorySeries {
  const dim = locate(result, dimensions[0])
  const ms = measures(result, measureCount)
  const first = ms[0] ?? locate(result, 'm0')
  const { keys: categories, at } = distinct(result, dim)
  const empty = () => categories.map((): number | null => null)

  let series: Series[]
  if (dimensions.length < 2) {
    series = ms.map((m, n) => {
      const values = empty()
      for (const row of result.rows) values[at(row)] = toNumber(row[m.i])
      return { name: measureLabels[n] || columnLabel(m.column), values }
    })
  } else {
    const split = locate(result, dimensions[1])
    const splitLabel = labeler(result, split)
    const bySeries = new Map<string, (number | null)[]>()
    for (const row of result.rows) {
      const name = splitLabel(row[split.i])
      let values = bySeries.get(name)
      if (!values) {
        values = empty()
        bySeries.set(name, values)
      }
      values[at(row)] = toNumber(row[first.i])
    }
    series = [...bySeries].map(([name, values]) => ({ name, values }))
  }

  let truncated = false
  if (series.length > MAX_SERIES) {
    const total = (s: Series) => s.values.reduce<number>((acc, v) => acc + Math.abs(v ?? 0), 0)
    const ranked = [...series].sort((a, b) => total(b) - total(a))
    const kept = new Set(ranked.slice(0, MAX_SERIES - 1))
    const rest = ranked.slice(MAX_SERIES - 1)
    series = series.filter((s) => kept.has(s))
    if (additive) {
      series.push({
        name: OTHER,
        other: true,
        values: categories.map((_, c) => sum(rest.map((s) => s.values[c]))),
      })
    } else {
      truncated = true
    }
  }
  return { categoryColumn: dim.column, valueColumn: first.column, categories, series, truncated }
}

export interface Slice {
  name: string
  value: number
  other?: boolean
}

/** Porciones de una tarta (primera dimensión y primera medida), de mayor a menor. */
export function slices(
  result: ChartResult,
  dimension: string | undefined,
): { valueColumn: ResultColumn; slices: Slice[] } {
  const dim = locate(result, dimension)
  const m = locate(result, 'm0')
  const all = result.rows
    .map((row) => ({ name: categoryText(row[dim.i], dim.column), value: toNumber(row[m.i]) ?? 0 }))
    .filter((s) => s.value > 0)
    .sort((a, b) => b.value - a.value)
  if (all.length <= MAX_SLICES) return { valueColumn: m.column, slices: all }
  const kept: Slice[] = all.slice(0, MAX_SLICES - 1)
  const rest = all.slice(MAX_SLICES - 1).reduce((acc, s) => acc + s.value, 0)
  return { valueColumn: m.column, slices: [...kept, { name: OTHER, value: rest, other: true }] }
}

export interface Kpi {
  valueColumn: ResultColumn
  value: number | null
  /** Con dimensión (tendencia): el valor del periodo anterior y su etiqueta. */
  previous: number | null
  previousLabel: string | null
  currentLabel: string | null
  /** Últimos valores, para la línea de tendencia. */
  trend: (number | null)[]
}

export const TREND_POINTS = 12

/** KPI: el valor de la primera medida; con una dimensión, el último punto frente al anterior. */
export function kpi(result: ChartResult, dimensions: string[]): Kpi {
  const m = locate(result, 'm0')
  const rows = result.rows
  if (!dimensions.length) {
    const row = rows[0]
    return {
      valueColumn: m.column,
      value: row ? toNumber(row[m.i]) : null,
      previous: null,
      previousLabel: null,
      currentLabel: null,
      trend: [],
    }
  }
  const dim = locate(result, dimensions[0])
  const label = labeler(result, dim)
  const last = rows.at(-1)
  const before = rows.at(-2)
  return {
    valueColumn: m.column,
    value: last ? toNumber(last[m.i]) : null,
    previous: before ? toNumber(before[m.i]) : null,
    currentLabel: last ? label(last[dim.i]) : null,
    previousLabel: before ? label(before[dim.i]) : null,
    trend: rows.slice(-TREND_POINTS).map((row) => toNumber(row[m.i])),
  }
}

export interface PivotRow {
  keys: string[]
  /** `cells[c][m]`: la medida `m` de la columna `c`. */
  cells: (number | null)[][]
}

export interface Pivot {
  rowColumns: ResultColumn[]
  columnColumn: ResultColumn
  measureColumns: ResultColumn[]
  /** Valores de la última dimensión (columnas de la tabla). */
  columnKeys: string[]
  rows: PivotRow[]
  /** Totales por columna, por fila y general (solo con medidas aditivas). */
  columnTotals: (number | null)[][] | null
  rowTotals: (number | null)[][] | null
  grandTotals: (number | null)[] | null
}

/** Tabla dinámica: filas por todas las dimensiones menos la última y columnas por la última. */
export function pivot(
  result: ChartResult,
  dimensions: string[],
  measureCount: number,
  additive: boolean,
): Pivot {
  const rowDims = dimensions.slice(0, -1).map((d) => locate(result, d))
  const colDim = locate(result, dimensions.at(-1))
  const ms = measures(result, measureCount)
  const { keys: columnKeys, at } = distinct(result, colDim)
  const byRow = new Map<string, PivotRow>()
  const rowLabels = rowDims.map((d) => labeler(result, d))
  for (const row of result.rows) {
    const keys = rowDims.map((d, n) => rowLabels[n]!(row[d.i]))
    const id = JSON.stringify(keys)
    let entry = byRow.get(id)
    if (!entry) {
      entry = { keys, cells: columnKeys.map(() => ms.map(() => null)) }
      byRow.set(id, entry)
    }
    entry.cells[at(row)] = ms.map((m) => toNumber(row[m.i]))
  }
  const rows = [...byRow.values()]
  const shape = {
    rowColumns: rowDims.map((d) => d.column),
    columnColumn: colDim.column,
    measureColumns: ms.map((m) => m.column),
    columnKeys,
    rows,
  }
  if (!additive) return { ...shape, columnTotals: null, rowTotals: null, grandTotals: null }
  const columnTotals = columnKeys.map((_, c) =>
    ms.map((_m, m) => sum(rows.map((r) => r.cells[c]?.[m]))),
  )
  const rowTotals = rows.map((r) => ms.map((_m, m) => sum(r.cells.map((cell) => cell[m]))))
  const grandTotals = ms.map((_m, m) => sum(rowTotals.map((t) => t[m])))
  return { ...shape, columnTotals, rowTotals, grandTotals }
}
