import { describe, expect, it } from 'vitest'
import type { GlobalFilter } from '../../../api/dashboards'
import {
  differsFromInitial,
  initialValues,
  normalize,
  presetRange,
  valuesFor,
  valuesFromParams,
  valuesToParams,
} from './values'

const filtro = (f: Partial<GlobalFilter> & Pick<GlobalFilter, 'id' | 'type'>): GlobalFilter => ({
  label: f.id,
  targets: [],
  ...f,
})

describe('normalize', () => {
  it('admite intervalos, atajos y descarta lo que no vale', () => {
    expect(normalize('date_range', { from: '2026-03-01T00:00:00', to: null })).toEqual({
      from: '2026-03-01',
      to: null,
    })
    expect(normalize('date_range', { from: 'ayer' })).toBeNull()
    expect(normalize('date_range', { preset: 'this_month', n: 5 })).toEqual({
      preset: 'this_month',
    })
    expect(normalize('date_range', { preset: 'last_n_days' })).toEqual({
      preset: 'last_n_days',
      n: 30,
    })
    expect(normalize('date_range', { preset: 'nunca' })).toBeNull()
    expect(normalize('date_range', ['2026-01-01'])).toBeNull()
  })

  it('las listas sin vacíos y los rangos con algún extremo', () => {
    expect(normalize('values', ['A', null, '', 0])).toEqual(['A', 0])
    expect(normalize('values', 'A')).toEqual(['A'])
    expect(normalize('values', [])).toBeNull()
    expect(normalize('number_range', { min: 10, max: 'x' })).toEqual({ min: 10, max: null })
    expect(normalize('number_range', { min: null })).toBeNull()
    expect(normalize('number_range', 5)).toBeNull()
  })
})

describe('valores de los componentes', () => {
  const filters = [
    filtro({
      id: 'periodo',
      type: 'date_range',
      default: { preset: 'this_year' },
      targets: [
        { component_id: 'a', column: 'fecha' },
        { component_id: 'b', column: 'alta' },
      ],
    }),
    filtro({
      id: 'zona',
      type: 'values',
      default: ['Norte'],
      targets: [{ component_id: 'b', column: 'zona' }],
    }),
    filtro({ id: 'importe', type: 'number_range' }),
  ]

  it('parte de los valores iniciales', () => {
    expect(initialValues(filters)).toEqual({
      periodo: { preset: 'this_year' },
      zona: ['Norte'],
      importe: null,
    })
  })

  it('cada componente recibe solo los filtros que le afectan, también los vacíos', () => {
    const values = { ...initialValues(filters), zona: null }
    expect(valuesFor({ filters }, 'a', values)).toEqual({ periodo: { preset: 'this_year' } })
    expect(valuesFor({ filters }, 'b', values)).toEqual({
      periodo: { preset: 'this_year' },
      zona: null,
    })
    expect(valuesFor({ filters }, 'c', values)).toEqual({})
  })

  it('detecta cambios respecto a los iniciales', () => {
    const values = initialValues(filters)
    expect(differsFromInitial(filters, values)).toBe(false)
    expect(differsFromInitial(filters, { ...values, importe: { min: 1 } })).toBe(true)
  })
})

describe('atajos de fecha', () => {
  // Martes, 16 de diciembre de 2026.
  const hoy = new Date(2026, 11, 16)

  it.each([
    ['today', undefined, ['2026-12-16', '2026-12-16']],
    ['yesterday', undefined, ['2026-12-15', '2026-12-15']],
    ['this_week', undefined, ['2026-12-14', '2026-12-16']],
    ['this_month', undefined, ['2026-12-01', '2026-12-16']],
    ['last_month', undefined, ['2026-11-01', '2026-11-30']],
    ['this_quarter', undefined, ['2026-10-01', '2026-12-16']],
    ['this_year', undefined, ['2026-01-01', '2026-12-16']],
    ['last_year', undefined, ['2025-01-01', '2025-12-31']],
    ['last_n_days', 7, ['2026-12-10', '2026-12-16']],
  ] as const)('%s', (preset, n, rango) => {
    expect(presetRange(preset, hoy, n)).toEqual(rango)
  })

  it('el mes pasado en enero es diciembre del año anterior', () => {
    expect(presetRange('last_month', new Date(2026, 0, 10))).toEqual(['2025-12-01', '2025-12-31'])
  })
})

describe('valores en la URL', () => {
  const filters = [
    filtro({ id: 'periodo', type: 'date_range', default: { preset: 'this_year' } }),
    filtro({ id: 'zona', type: 'values' }),
    filtro({ id: 'importe', type: 'number_range' }),
  ]

  it('solo guarda lo que difiere del inicial y conserva otros parámetros', () => {
    const params = valuesToParams(
      filters,
      { periodo: null, zona: ['Norte', 3], importe: null },
      new URLSearchParams('borrador=1&f.viejo=1'),
    )
    expect([...params]).toEqual([
      ['borrador', '1'],
      ['f.periodo', 'null'],
      ['f.zona', '["Norte",3]'],
    ])
    expect(valuesFromParams(filters, params)).toEqual({
      periodo: null,
      zona: ['Norte', 3],
      importe: null,
    })
  })

  it('lo que no vale en la URL deja el valor inicial o se descarta', () => {
    const params = new URLSearchParams({
      'f.periodo': '{roto',
      'f.zona': '"Sur"',
      'f.importe': '{"min":"x"}',
    })
    expect(valuesFromParams(filters, params)).toEqual({
      periodo: { preset: 'this_year' },
      zona: ['Sur'],
      importe: null,
    })
  })
})
