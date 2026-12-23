import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { ComponentData, DashboardComponent } from '../api/dashboards'
import { renderWithProviders } from '../test/render'
import { ChartWidget } from './ChartWidget'

// ECharts necesita medir el DOM: en las pruebas basta con ver qué recibe.
vi.mock('./EChart', () => ({
  EChart: ({ label, option }: { label: string; option: { series: { type: string }[] } }) => (
    <figure aria-label={label} data-series={option.series.map((s) => s.type).join(',')} />
  ),
}))

const datos = (rows: unknown[][], extra: ComponentData['columns'] = []): ComponentData => ({
  columns: [
    { name: 'provincia', type: 'string', label: 'Provincia' },
    { name: 'm0', type: 'number', label: 'Importe', format: 'currency:EUR' },
    ...extra,
  ],
  rows,
  limit: 1000,
  snapshot_finished_at: null,
})

function componente(type: DashboardComponent['type'], extra: object = {}): DashboardComponent {
  return {
    id: 'c1',
    type,
    title: 'Ventas',
    data: {
      dataset_id: 1,
      dimensions: ['provincia'],
      measures: [{ func: 'sum', column: 'importe' }],
    },
    ...extra,
  } as DashboardComponent
}

const plain = (text: string | null) => (text ?? '').replace(/\u00a0|\u202f/g, ' ')

describe('componentes de visualización', () => {
  it('estados de carga, error y vacío', () => {
    const { rerender } = renderWithProviders(<ChartWidget component={componente('bar')} loading />)
    expect(screen.getByLabelText('Cargando datos')).toBeInTheDocument()

    rerender(<ChartWidget component={componente('bar')} error={new Error('Sin conexión')} />)
    expect(screen.getByRole('alert')).toBeInTheDocument()

    rerender(<ChartWidget component={componente('bar')} result={datos([])} />)
    expect(screen.getByText('Sin datos para estos filtros')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ver como tabla' })).not.toBeInTheDocument()
  })

  it('gráfico de barras con vista de tabla accesible', async () => {
    renderWithProviders(
      <ChartWidget
        component={componente('bar')}
        result={datos([
          ['Valencia', 150],
          ['Alicante', 30],
        ])}
        fetching
      />,
    )
    const seccion = screen.getByRole('region', { name: 'Ventas' })
    expect(within(seccion).getByRole('figure', { name: 'Gráfico: Ventas' })).toHaveAttribute(
      'data-series',
      'bar',
    )
    expect(seccion.querySelector('[aria-busy="true"]')).not.toBeNull()

    await userEvent.click(screen.getByRole('button', { name: 'Ver como tabla' }))
    const tabla = screen.getByRole('table', { name: 'Datos de Ventas' })
    expect(within(tabla).getByText('Valencia')).toBeInTheDocument()
    expect(plain(within(tabla).getAllByRole('cell')[1]!.textContent)).toBe('150,00 €')
    expect(screen.getByRole('button', { name: 'Ver como gráfico' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('KPI con variación frente al periodo anterior', () => {
    const result: ComponentData = {
      ...datos([
        ['ene', 100],
        ['feb', 80],
      ]),
      columns: [
        { name: 'mes', type: 'string', label: 'Mes' },
        { name: 'm0', type: 'number', label: 'Importe', format: 'currency:EUR' },
      ],
    }
    const kpi = componente('kpi', {
      data: { dataset_id: 1, dimensions: ['mes'], measures: [{ func: 'sum', column: 'importe' }] },
      options: { up_is_good: false },
    })
    renderWithProviders(<ChartWidget component={kpi} result={result} />)
    expect(plain(screen.getByText(/80,00/).textContent)).toBe('80,00 €')
    expect(plain(screen.getByText(/-20/).textContent)).toBe('-20 %')
    expect(screen.getByText('frente a ene')).toBeInTheDocument()
  })

  it('tabla ordenable por columna', async () => {
    renderWithProviders(
      <ChartWidget
        component={componente('table')}
        result={datos([
          ['Valencia', 150],
          ['Alicante', 30],
          ['Castellón', 1000],
        ])}
      />,
    )
    const tabla = screen.getByRole('table', { name: 'Datos de Ventas' })
    const primera = () => within(tabla).getAllByRole('row')[1]!.textContent
    expect(primera()).toContain('Valencia')
    const importe = within(tabla).getByRole('columnheader', { name: /Importe/ })
    await userEvent.click(within(importe).getByRole('button'))
    // Los números se ordenan primero de mayor a menor.
    expect(importe).toHaveAttribute('aria-sort', 'descending')
    expect(primera()).toContain('Castellón')
    await userEvent.click(within(importe).getByRole('button'))
    expect(importe).toHaveAttribute('aria-sort', 'ascending')
    expect(primera()).toContain('Alicante')
  })

  it('tabla dinámica con totales', () => {
    const result: ComponentData = {
      columns: [
        { name: 'provincia', type: 'string', label: 'Provincia' },
        { name: 'mes', type: 'string', label: 'Mes' },
        { name: 'm0', type: 'integer', label: 'Ventas' },
      ],
      rows: [
        ['Valencia', 'ene', 2],
        ['Valencia', 'feb', 3],
        ['Alicante', 'ene', 1],
      ],
      limit: 1000,
      snapshot_finished_at: null,
    }
    const pivot = componente('pivot', {
      data: {
        dataset_id: 1,
        dimensions: ['provincia', 'mes'],
        measures: [{ func: 'count' }],
      },
    })
    renderWithProviders(<ChartWidget component={pivot} result={result} />)
    const tabla = screen.getByRole('table', { name: 'Datos de Ventas' })
    const valencia = within(tabla).getByRole('rowheader', { name: 'Valencia' }).closest('tr')!
    expect(
      within(valencia)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(['2', '3', '5'])
    const totales = within(tabla).getByRole('rowheader', { name: 'Total' }).closest('tr')!
    expect(
      within(totales)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(['3', '3', '6'])
  })

  it('texto en Markdown sin HTML incrustado', () => {
    const texto = {
      id: 't',
      type: 'text',
      title: null,
      text: '## Resumen\n\nVentas **al alza**. <script>alert(1)</script> [Más](javascript:alert(1))',
    } as DashboardComponent
    const { container } = renderWithProviders(<ChartWidget component={texto} />)
    expect(screen.getByRole('heading', { name: 'Resumen' })).toBeInTheDocument()
    expect(screen.getByText('al alza').tagName).toBe('STRONG')
    expect(container.querySelector('script')).toBeNull()
    expect(screen.getByText('Más').closest('a')?.getAttribute('href') ?? '').not.toContain(
      'javascript',
    )
  })
})
