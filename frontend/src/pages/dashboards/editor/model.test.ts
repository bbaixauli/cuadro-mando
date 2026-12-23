import { describe, expect, it } from 'vitest'
import type { DashboardSpec, GlobalFilter } from '../../../api/dashboards'
import type { Dataset } from '../../../api/datasets'
import { initHistory, push, redo, seal, undo } from './history'
import {
  addComponent,
  addFilter,
  applyLayout,
  blockingFilterIssues,
  changeFilterType,
  changeType,
  componentIssues,
  duplicateComponent,
  filterIssues,
  removeComponent,
  removeFilter,
  setTarget,
  specIssues,
  suggestTargets,
  updateComponent,
} from './model'

const vacio: DashboardSpec = { version: 1, row_height: 60, components: [], filters: [] }

describe('historial', () => {
  it('deshace y rehace, y un cambio nuevo descarta lo rehacible', () => {
    let h = initHistory(1)
    h = push(h, 2)
    h = push(h, 3)
    h = undo(h)
    expect(h.present).toBe(2)
    h = undo(h)
    h = undo(h) // sin más pasos: no cambia
    expect(h.present).toBe(1)
    h = redo(h)
    expect(h.present).toBe(2)
    h = push(h, 9)
    expect(h.future).toEqual([])
    expect(redo(h).present).toBe(9)
  })

  it('funde los cambios seguidos del mismo grupo', () => {
    let h = initHistory('')
    for (const texto of ['V', 'Ve', 'Ven', 'Vent']) h = push(h, texto, 'titulo')
    h = push(h, 'Ventas', 'titulo')
    expect(h.past).toEqual([''])
    h = seal(h)
    h = push(h, 'Ventas 2026', 'titulo')
    expect(h.past).toEqual(['', 'Ventas'])
    expect(undo(undo(h)).present).toBe('')
  })
})

describe('modelo del editor', () => {
  it('añade componentes debajo de los existentes, con ids únicos', () => {
    const a = addComponent(vacio, 'bar', 7)
    expect(a.id).toBe('bar-1')
    const b = addComponent(a.spec, 'bar')
    expect(b.id).toBe('bar-2')
    const [primero, segundo] = b.spec.components
    expect(primero!.position).toEqual({ x: 0, y: 0, w: 6, h: 6 })
    expect(segundo!.position.y).toBe(6)
    expect(primero!.data?.dataset_id).toBe(7)
    const texto = addComponent(b.spec, 'text')
    expect(texto.spec.components.at(-1)).toMatchObject({ type: 'text', data: null, text: '' })
  })

  it('duplica, actualiza y quita (también de los destinos de filtros)', () => {
    const { spec, id } = addComponent(vacio, 'kpi', 1)
    const copia = duplicateComponent(spec, id)!
    expect(copia.id).toBe('kpi-2')
    expect(copia.spec.components[1]!.position.y).toBe(3)
    const titulado = updateComponent(copia.spec, 'kpi-2', (c) => ({ ...c, title: 'Total' }))
    expect(titulado.components.map((c) => c.title)).toEqual([null, 'Total'])
    const conFiltro: DashboardSpec = {
      ...titulado,
      filters: [
        {
          id: 'f',
          label: 'Fecha',
          type: 'date_range',
          targets: [
            { component_id: 'kpi-1', column: 'fecha' },
            { component_id: 'kpi-2', column: 'fecha' },
          ],
          source: null,
          default: null,
        },
      ],
    }
    const sin = removeComponent(conFiltro, 'kpi-1')
    expect(sin.components.map((c) => c.id)).toEqual(['kpi-2'])
    expect(sin.filters[0]!.targets).toEqual([{ component_id: 'kpi-2', column: 'fecha' }])
  })

  it('aplica la rejilla solo si cambia algo', () => {
    const { spec } = addComponent(vacio, 'kpi', 1)
    expect(applyLayout(spec, [{ i: 'kpi-1', x: 0, y: 0, w: 3, h: 3 }])).toBe(spec)
    const movido = applyLayout(spec, [{ i: 'kpi-1', x: 3, y: 0, w: 4, h: 3 }])
    expect(movido.components[0]!.position).toEqual({ x: 3, y: 0, w: 4, h: 3 })
  })

  it('al cambiar de tipo conserva lo compatible', () => {
    let { spec } = addComponent(vacio, 'line', 1)
    spec = updateComponent(spec, 'line-1', (c) => ({
      ...c,
      data: { ...c.data!, dimensions: ['mes', 'provincia'] },
    }))
    const tarta = changeType(spec.components[0]!, 'pie')
    expect(tarta.data?.dimensions).toEqual(['mes'])
    expect(tarta.data?.dataset_id).toBe(1)
    expect(changeType(tarta, 'text')).toMatchObject({ data: null, text: '' })
    expect(changeType(changeType(tarta, 'text'), 'kpi').data?.measures).toHaveLength(1)
  })

  it('avisa de lo que el servidor rechazaría', () => {
    const { spec } = addComponent(vacio, 'bar')
    expect(componentIssues(spec.components[0]!)).toEqual(['dataset'])
    const barra = { ...spec.components[0]!, data: { ...spec.components[0]!.data!, dataset_id: 3 } }
    expect(componentIssues(barra)).toEqual(['dimensionsMin'])
    const sinColumna = {
      ...barra,
      data: {
        ...barra.data,
        dimensions: ['mes'],
        measures: [{ func: 'sum' as const, column: null, label: null, format: null }],
      },
    }
    expect(componentIssues(sinColumna)).toEqual(['measureColumn'])
    const tabla = {
      ...barra,
      id: 'tabla-1',
      type: 'table' as const,
      data: { ...barra.data, columns: ['a'] },
    }
    expect(componentIssues(tabla)).toEqual(['columnsAndMeasures'])
    expect(componentIssues({ ...tabla, data: { ...tabla.data, measures: [] } })).toEqual([])
    expect(specIssues({ ...vacio, components: [barra, tabla] }).size).toBe(2)
  })
})

describe('filtros globales', () => {
  const ventas = {
    id: 7,
    name: 'Ventas',
    columns: [
      { name: 'provincia', type: 'string' },
      { name: 'fecha', type: 'date' },
      { name: 'importe', type: 'number' },
    ],
  } as unknown as Dataset
  const conDatos = (() => {
    let s = addComponent(vacio, 'bar', 7).spec
    s = addComponent(s, 'kpi', 7).spec
    return addComponent(s, 'text').spec
  })()

  it('al añadir un periodo se enlaza con la única columna de fecha de cada componente', () => {
    const { spec, id } = addFilter(conDatos, 'date_range', 'Periodo', [ventas])
    expect(id).toBe('filtro-1')
    expect(spec.filters[0]?.targets).toEqual([
      { component_id: 'bar-1', column: 'fecha' },
      { component_id: 'kpi-1', column: 'fecha' },
    ])
    expect(addFilter(spec, 'number_range', 'Importe', [ventas]).spec.filters[1]).toMatchObject({
      id: 'filtro-2',
      targets: [],
    })
  })

  it('una lista sugiere la columna de su origen', () => {
    const filtro: GlobalFilter = {
      id: 'zona',
      label: 'Zona',
      type: 'values',
      targets: [{ component_id: 'bar-1', column: 'importe' }],
      source: { dataset_id: 7, column: 'provincia' },
    }
    // El destino que ya existe se respeta.
    expect(suggestTargets(conDatos, filtro, [ventas]).targets).toEqual([
      { component_id: 'bar-1', column: 'importe' },
      { component_id: 'kpi-1', column: 'provincia' },
    ])
  })

  it('enlaza, cambia y desenlaza conservando el orden', () => {
    let f: GlobalFilter = { id: 'f', label: 'F', type: 'values', targets: [] }
    f = setTarget(f, 'a', 'x')
    f = setTarget(f, 'b', 'y')
    f = setTarget(f, 'a', 'z')
    expect(f.targets).toEqual([
      { component_id: 'a', column: 'z' },
      { component_id: 'b', column: 'y' },
    ])
    expect(setTarget(f, 'a', null).targets).toEqual([{ component_id: 'b', column: 'y' }])
  })

  it('otro tipo descarta origen y valor inicial', () => {
    const f: GlobalFilter = {
      id: 'f',
      label: 'F',
      type: 'values',
      targets: [{ component_id: 'a', column: 'x' }],
      source: { dataset_id: 1, column: 'x' },
      default: ['A'],
    }
    expect(changeFilterType(f, 'number_range')).toEqual({
      ...f,
      type: 'number_range',
      source: null,
      default: null,
    })
    expect(changeFilterType(f, 'values')).toBe(f)
  })

  it('avisa de filtros sin nombre, sin origen o sin componentes', () => {
    const f: GlobalFilter = { id: 'f', label: ' ', type: 'values', targets: [] }
    expect(filterIssues(f)).toEqual(['label', 'source', 'targets'])
    expect(filterIssues({ ...f, label: 'F', source: { table_id: 3, value_column: 'c' } })).toEqual([
      'targets',
    ])
    const spec = {
      ...vacio,
      filters: [f, { ...f, id: 'g', label: 'G', type: 'date_range' as const }],
    }
    // No apuntar a nada no impide guardar.
    expect([...blockingFilterIssues(spec)]).toEqual([['f', ['label', 'source']]])
  })

  it('cambiar el dataset de un componente o quitarlo lo desenlaza; quitar el filtro también', () => {
    const { spec } = addFilter(conDatos, 'date_range', 'Periodo', [ventas])
    const otro = updateComponent(spec, 'bar-1', (c) => ({
      ...c,
      data: { ...c.data!, dataset_id: 8 },
    }))
    expect(otro.filters[0]?.targets.map((t) => t.component_id)).toEqual(['kpi-1'])
    const titulado = updateComponent(spec, 'bar-1', (c) => ({ ...c, title: 'Ventas' }))
    expect(titulado.filters).toBe(spec.filters)
    expect(removeComponent(spec, 'kpi-1').filters[0]?.targets).toHaveLength(1)
    expect(removeFilter(spec, 'filtro-1').filters).toEqual([])
  })
})
