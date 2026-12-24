import { describe, expect, it } from 'vitest'
import {
  chooseDataset,
  emptyForm,
  fromDefinition,
  problems,
  removeSource,
  slug,
  toDefinition,
  uniqueName,
  updateSource,
} from './combinedForm'

const col = (name: string) => ({ name, type: 'string' as const, label: null, format: null })
const ventas = {
  id: 1,
  name: 'Ventas 2026',
  columns: [col('id'), col('provincia'), col('importe')],
}
const provincias = { id: 2, name: 'Provincias', columns: [col('id'), col('nombre')] }

function cruce() {
  let form = emptyForm()
  const [a, b] = form.sources.map((s) => s.key)
  form = chooseDataset(form, a!, ventas)
  form = chooseDataset(form, b!, provincias)
  form = updateSource(form, b!, {
    join: 'inner',
    on: [{ source: a!, column: 'provincia', otherColumn: 'nombre' }],
  })
  return { ...form, name: 'Ventas por comunidad' }
}

describe('combinedForm', () => {
  it('alias a partir del nombre', () => {
    expect(slug('Ventas 2026')).toBe('ventas_2026')
    expect(slug('Año fiscal')).toBe('ano_fiscal')
    expect(slug('2026')).toBe('t_2026')
    expect(slug('¡!')).toBe('t')
  })

  it('nombres de columna únicos', () => {
    expect(uniqueName('id', 'p', new Set())).toBe('id')
    expect(uniqueName('id', 'p', new Set(['id']))).toBe('p_id')
    expect(uniqueName('id', 'p', new Set(['id', 'p_id']))).toBe('p_id_2')
  })

  it('elegir datasets incluye sus columnas sin repetir nombres', () => {
    const form = cruce()
    expect(form.sources.map((s) => s.alias)).toEqual(['ventas_2026', 'provincias'])
    expect(form.sources[1]!.columns.map((c) => c.name)).toEqual(['provincias_id', 'nombre'])
    expect(problems(form)).toEqual([])
  })

  it('genera la definición con los alias', () => {
    const definition = toDefinition(cruce())
    expect(definition.sources[0]).toEqual({ alias: 'ventas_2026', dataset_id: 1 })
    expect(definition.sources[1]).toEqual({
      alias: 'provincias',
      dataset_id: 2,
      join: 'inner',
      on: [{ source: 'ventas_2026', column: 'provincia', other_column: 'nombre' }],
    })
    expect(definition.columns).toHaveLength(5)
    expect(definition.columns[3]).toEqual({
      source: 'provincias',
      column: 'id',
      name: 'provincias_id',
    })
  })

  it('cambiar el alias no rompe las condiciones', () => {
    let form = cruce()
    form = updateSource(form, form.sources[0]!.key, { alias: 'v' })
    expect(toDefinition(form).sources[1]!.on![0]!.source).toBe('v')
  })

  it('recupera una definición guardada', () => {
    const definition = toDefinition(cruce())
    definition.columns = definition.columns.filter((c) => c.name !== 'importe')
    const form = fromDefinition('Cruce', null, definition, [ventas, provincias])
    expect(form.sources[0]!.columns.find((c) => c.column === 'importe')!.include).toBe(false)
    expect(toDefinition(form)).toEqual(definition)
  })

  it('quitar un componente quita las condiciones que lo nombran', () => {
    let form = cruce()
    form = { ...form, sources: [...form.sources, { ...form.sources[1]!, key: 'x', alias: 'x' }] }
    form = removeSource(form, form.sources[0]!.key)
    expect(form.sources.every((s) => s.on.length === 0)).toBe(true)
  })

  it('detecta lo que falta', () => {
    const form = emptyForm()
    const codes = problems(form).map((p) => p.code)
    expect(codes).toEqual(['name', 'dataset', 'dataset', 'conditions', 'noColumns'])
    const repetidos = cruce()
    repetidos.sources[1]!.columns[0]!.name = 'id'
    repetidos.sources[1]!.alias = 'Mal'
    expect(problems(repetidos).map((p) => p.code)).toEqual(['alias', 'nameRepeated'])
  })
})
