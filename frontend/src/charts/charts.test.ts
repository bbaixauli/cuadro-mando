import { describe, expect, it } from 'vitest'
import { formatChange, formatValue, relativeChange } from './format'
import { buildOption, cartesianOption, pieLegend, pieOption } from './options'
import { CATEGORICAL, CHROME, OTHER_COLOR, SeriesColors } from './palette'
import { categorySeries, type ChartResult, kpi, OTHER, pivot, slices } from './shape'

/** Intl usa espacios duros entre cifra y símbolo. */
const plain = (text: string) => text.replace(/\u00a0|\u202f/g, ' ')

describe('formato en castellano', () => {
  it.each([
    [1234567.891, 'number:2', 'number', '1.234.567,89'],
    [0.256, 'percent:1', 'number', '25,6 %'],
    [1500, 'currency:EUR', 'number', '1500,00 €'],
    [12500, 'currency:EUR', 'number', '12.500,00 €'],
    ['2026-03-05', 'date', 'date', '5/3/26'],
    ['14:30:00', 'time', 'time', '14:30'],
    ['V1', 'text', 'string', 'V1'],
    [true, null, 'boolean', 'Sí'],
    [12345.678, null, 'number', '12.345,68'],
    ['12345.5', null, 'decimal', '12.345,5'],
    [42, null, 'integer', '42'],
    [null, 'number:2', 'number', '—'],
  ])('%s con %s', (value, format, type, expected) => {
    expect(plain(formatValue(value, format, type))).toBe(expected)
  })

  it('compacta para ejes y variaciones con signo', () => {
    expect(plain(formatValue(2_500_000, 'currency:EUR', 'number', { compact: true }))).toBe(
      '2,5 M €',
    )
    expect(plain(formatValue(15000, null, 'integer', { compact: true }))).toBe('15 mil')
    expect(relativeChange(120, 100)).toBeCloseTo(0.2)
    expect(relativeChange(120, 0)).toBeNull()
    expect(plain(formatChange(0.2))).toBe('+20 %')
    expect(plain(formatChange(-0.054))).toBe('-5,4 %')
  })
})

const ventas: ChartResult = {
  columns: [
    { name: 'mes', type: 'string', label: 'Mes' },
    { name: 'provincia', type: 'string', label: 'Provincia' },
    { name: 'm0', type: 'number', label: 'Importe', format: 'currency:EUR' },
    { name: 'm1', type: 'integer', label: 'Ventas' },
  ],
  rows: [
    ['ene', 'Valencia', 100, 2],
    ['ene', 'Alicante', 40, 1],
    ['feb', 'Valencia', 80, 3],
    ['feb', 'Castellón', 10, 1],
  ],
}

describe('forma de los datos', () => {
  it('series por medida con una dimensión', () => {
    const one = {
      columns: [ventas.columns[0]!, ventas.columns[2]!, ventas.columns[3]!],
      rows: [
        ['ene', 140, 3],
        ['feb', 90, 4],
      ],
    }
    const shaped = categorySeries(one, ['mes'], 2, { measureLabels: ['', 'Nº de ventas'] })
    expect(shaped.categories).toEqual(['ene', 'feb'])
    expect(shaped.series).toEqual([
      { name: 'Importe', values: [140, 90] },
      { name: 'Nº de ventas', values: [3, 4] },
    ])
  })

  it('series por la segunda dimensión, con huecos', () => {
    const shaped = categorySeries(ventas, ['mes', 'provincia'], 2)
    expect(shaped.series).toEqual([
      { name: 'Valencia', values: [100, 80] },
      { name: 'Alicante', values: [40, null] },
      { name: 'Castellón', values: [null, 10] },
    ])
    expect(shaped.valueColumn.format).toBe('currency:EUR')
  })

  it('agrupa en «Otros» las series que no caben, o las quita si no se pueden sumar', () => {
    const rows = Array.from({ length: 10 }, (_, i) => ['ene', `P${i}`, 10 - i, 1])
    const many = { ...ventas, rows }
    const shaped = categorySeries(many, ['mes', 'provincia'], 1)
    expect(shaped.series).toHaveLength(8)
    expect(shaped.series.at(-1)).toEqual({ name: OTHER, other: true, values: [3 + 2 + 1] })
    const avg = categorySeries(many, ['mes', 'provincia'], 1, { additive: false })
    expect(avg.series).toHaveLength(7)
    expect(avg.truncated).toBe(true)
  })

  it('porciones de mayor a menor, con «Otros» a partir de la sexta', () => {
    const result: ChartResult = {
      columns: [ventas.columns[1]!, ventas.columns[2]!],
      rows: [
        ['A', 5],
        ['B', 50],
        ['C', 0],
        ['D', 4],
        ['E', 3],
        ['F', 2],
        ['G', 1],
        ['H', 1],
      ],
    }
    const { slices: shaped } = slices(result, 'provincia')
    expect(shaped.map((s) => s.name)).toEqual(['B', 'A', 'D', 'E', 'F', OTHER])
    expect(shaped.at(-1)).toEqual({ name: OTHER, value: 2, other: true })
  })

  it('KPI con tendencia y sin dimensión', () => {
    const result: ChartResult = {
      columns: [{ name: 'mes', type: 'string' }, ventas.columns[2]!],
      rows: [
        ['ene', 100],
        ['feb', 120],
        ['mar', 90],
      ],
    }
    expect(kpi(result, ['mes'])).toMatchObject({
      value: 90,
      previous: 120,
      currentLabel: 'mar',
      previousLabel: 'feb',
      trend: [100, 120, 90],
    })
    const total = { columns: [ventas.columns[2]!], rows: [[310]] }
    expect(kpi(total, [])).toMatchObject({ value: 310, previous: null, trend: [] })
    expect(kpi({ ...total, rows: [] }, []).value).toBeNull()
  })

  it('tabla dinámica con totales solo si se pueden sumar', () => {
    const data = pivot(ventas, ['provincia', 'mes'], 1, true)
    expect(data.columnKeys).toEqual(['ene', 'feb'])
    expect(data.rows.map((r) => [r.keys, r.cells])).toEqual([
      [['Valencia'], [[100], [80]]],
      [['Alicante'], [[40], [null]]],
      [['Castellón'], [[null], [10]]],
    ])
    expect(data.rowTotals).toEqual([[180], [40], [10]])
    expect(data.columnTotals).toEqual([[140], [90]])
    expect(data.grandTotals).toEqual([230])
    expect(pivot(ventas, ['provincia', 'mes'], 1, false).grandTotals).toBeNull()
  })
})

describe('colores y opciones de los gráficos', () => {
  it('cada serie conserva su color aunque cambien las demás', () => {
    const colors = new SeriesColors()
    expect(colors.color('Valencia', 'light')).toBe(CATEGORICAL.light[0])
    expect(colors.color('Alicante', 'light')).toBe(CATEGORICAL.light[1])
    // Sin Valencia (filtrada), Alicante sigue igual; en oscuro, el tono oscuro de su posición.
    expect(colors.color('Alicante', 'dark')).toBe(CATEGORICAL.dark[1])
    expect(colors.color('Otros', 'light', true)).toBe(OTHER_COLOR.light)
  })

  it('barras finas con extremo redondeado y leyenda solo con varias series', () => {
    const one = categorySeries(
      { columns: [ventas.columns[0]!, ventas.columns[2]!], rows: [['ene', 1]] },
      ['mes'],
      1,
    )
    const option = cartesianOption(one, 'bar', {}, 'light', new SeriesColors()) as {
      legend: { show?: boolean }
      series: { barMaxWidth: number; itemStyle: { borderRadius: number[] } }[]
      xAxis: { type: string }
    }
    expect(option.legend.show).toBe(false)
    expect(option.series[0]!.barMaxWidth).toBe(24)
    expect(option.series[0]!.itemStyle.borderRadius).toEqual([4, 4, 0, 0])
    expect(option.xAxis.type).toBe('category')

    const horizontal = cartesianOption(
      categorySeries(ventas, ['mes', 'provincia'], 1),
      'bar',
      { horizontal: true, stacked: true },
      'dark',
      new SeriesColors(),
    ) as {
      legend: { data: string[] }
      series: { stack: string; itemStyle: { borderRadius: unknown; borderColor: string } }[]
      yAxis: { type: string }
    }
    expect(horizontal.legend.data).toEqual(['Valencia', 'Alicante', 'Castellón'])
    expect(horizontal.yAxis.type).toBe('category')
    expect(horizontal.series.map((s) => s.itemStyle.borderRadius)).toEqual([0, 0, [0, 4, 4, 0]])
    expect(horizontal.series[0]!.itemStyle.borderColor).toBe(CHROME.dark.surface)
  })

  it('líneas de 2 px y áreas con relleno suave', () => {
    const colors = new SeriesColors()
    const component = {
      id: 'c',
      type: 'area' as const,
      data: {
        dataset_id: 1,
        dimensions: ['mes'],
        measures: [{ func: 'sum' as const, column: 'importe' }],
      },
    }
    const result = { columns: [ventas.columns[0]!, ventas.columns[2]!], rows: [['ene', 1]] }
    const option = buildOption(
      component as Parameters<typeof buildOption>[0],
      result as Parameters<typeof buildOption>[1],
      'light',
      colors,
    ) as { series: { lineStyle: { width: number }; areaStyle: { opacity: number } }[] }
    expect(option.series[0]!.lineStyle.width).toBe(2)
    expect(option.series[0]!.areaStyle.opacity).toBe(0.1)
    const kpiOption = buildOption(
      { ...component, type: 'kpi' } as Parameters<typeof buildOption>[0],
      result as Parameters<typeof buildOption>[1],
      'light',
      colors,
    )
    expect(kpiOption).toBeNull()
  })
})

describe('etiquetas de categoría', () => {
  it('las fechas mensuales se nombran por mes y año', () => {
    const result: ChartResult = {
      columns: [
        { name: 'mes', type: 'date' },
        { name: 'm0', type: 'number' },
      ],
      rows: [
        ['2026-01-01', 1],
        ['2026-02-01', 2],
      ],
    }
    expect(categorySeries(result, ['mes'], 1).categories).toEqual(['ene 2026', 'feb 2026'])
    expect(kpi(result, ['mes']).previousLabel).toBe('ene 2026')
    const diarias = { ...result, rows: [...result.rows, ['2026-02-15', 3]] }
    expect(categorySeries(diarias, ['mes'], 1).categories).toEqual(['1/1/26', '1/2/26', '15/2/26'])
  })
})

describe('tartas', () => {
  const data = [
    { name: 'Administración', value: 75 },
    { name: 'Acceso', value: 25 },
  ]

  it('la leyenda (HTML) lleva la proporción y el mismo color que la porción', () => {
    const colors = new SeriesColors()
    const legend = pieLegend(data, 'light', colors)
    expect(legend.map((l) => [l.name, l.share])).toEqual([
      ['Administración', '75\u00a0%'],
      ['Acceso', '25\u00a0%'],
    ])
    const option = pieOption(data, { type: 'integer' }, true, 'light', colors)
    const [serie] = option.series as {
      label: { show: boolean }
      data: { itemStyle: { color: string } }[]
    }[]
    expect(legend.map((l) => l.color)).toEqual(serie?.data.map((d) => d.itemStyle.color))
    // Ni leyenda en el lienzo (se paginaba) ni etiquetas exteriores (se cortaban).
    expect((option.legend as { show: boolean }).show).toBe(false)
    expect(serie?.label.show).toBe(false)
  })

  it('sin leyenda con una sola porción', () => {
    expect(pieLegend([{ name: 'Todo', value: 3 }], 'light', new SeriesColors())).toEqual([])
  })
})
