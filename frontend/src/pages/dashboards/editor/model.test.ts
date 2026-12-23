import { describe, expect, it } from 'vitest'
import type { DashboardSpec } from '../../../api/dashboards'
import { initHistory, push, redo, seal, undo } from './history'
import {
  addComponent,
  applyLayout,
  changeType,
  componentIssues,
  duplicateComponent,
  removeComponent,
  specIssues,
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
