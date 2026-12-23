import type { ColumnMeta, ParamType, PreviewResult, QueryDetail } from '../../api/savedQueries'

/** Valores de los parámetros tal como se escriben en el formulario. */
export type Values = Record<string, string>

/**
 * Valor (texto del formulario) convertido al JSON que espera la API. Los números viajan como texto
 * (la API los convierte sin perder precisión decimal).
 */
export function toJson(type: ParamType | undefined, value: string): unknown {
  if (value === '') return null
  if (type === 'boolean') return value === 'true'
  return value
}

export function fromJson(value: unknown): string {
  return value === null || value === undefined ? '' : String(value)
}

/** Columnas del resultado de la vista previa, conservando etiqueta y formato de las conocidas. */
export function mergeColumns(current: ColumnMeta[], result: PreviewResult): ColumnMeta[] {
  const known = new Map(current.map((c) => [c.name, c]))
  return result.columns.map((c) => ({
    ...known.get(c.name),
    name: c.name,
    type: c.type,
    source_type: c.source_type,
  }))
}

/** Quien edita la consulta siempre; con permiso de ejecución, si admite ejecución bajo demanda. */
export function canRunQuery(query: QueryDetail): boolean {
  return (
    query.permissions.includes('edit') || (query.on_demand && query.permissions.includes('execute'))
  )
}
