/**
 * Opciones de ECharts para cada tipo de gráfico, con las normas de marca comunes: líneas de 2 px,
 * barras de 24 px como máximo con el extremo redondeado (4 px) y la base recta, separación de
 * 2 px del color de la superficie entre piezas, rejilla y ejes finos y discretos, leyenda solo con
 * dos o más series, textos en las tintas del sistema (nunca del color de la serie) y tooltip.
 */

import type { EChartsOption } from 'echarts'
import { formatShare, formatValue } from './format'
import { CHROME, type Scheme, type SeriesColors } from './palette'
import type { ComponentData, DashboardComponent } from '../api/dashboards'
import { categorySeries, type CategorySeries, type Slice, slices as toSlices } from './shape'

/** Funciones cuyos valores se pueden sumar (totales, «Otros»). */
export const ADDITIVE = new Set<string>(['sum', 'count'])

export interface CartesianOptions {
  stacked?: boolean
  horizontal?: boolean
}

const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
/** Más puntos que esto: la línea sin marcadores (se ven al pasar por encima). */
const MAX_MARKERS = 31

function base(scheme: Scheme, legend: boolean, names: string[]): EChartsOption {
  const chrome = CHROME[scheme]
  return {
    backgroundColor: 'transparent',
    animationDuration: 300,
    textStyle: { fontFamily: FONT, color: chrome.text },
    aria: { enabled: false }, // la descripción accesible y la vista de tabla son nuestras
    legend: legend
      ? {
          type: 'scroll',
          top: 0,
          left: 0,
          data: names,
          icon: 'roundRect',
          itemWidth: 12,
          itemHeight: 12,
          textStyle: { color: chrome.textSecondary },
          pageTextStyle: { color: chrome.textSecondary },
        }
      : { show: false },
  }
}

export function cartesianOption(
  data: CategorySeries,
  kind: 'line' | 'bar' | 'area',
  { stacked = false, horizontal = false }: CartesianOptions,
  scheme: Scheme,
  colors: SeriesColors,
): EChartsOption {
  const chrome = CHROME[scheme]
  const legend = data.series.length >= 2
  const value = (v: unknown) => formatValue(v, data.valueColumn.format, data.valueColumn.type)
  const compact = (v: unknown) =>
    formatValue(v, data.valueColumn.format, data.valueColumn.type, { compact: true })
  const isBar = kind === 'bar'
  const categoryAxis = {
    type: 'category' as const,
    data: data.categories,
    boundaryGap: isBar,
    axisLine: { lineStyle: { color: chrome.axis } },
    axisTick: { show: false },
    axisLabel: { color: chrome.textSecondary, hideOverlap: true },
  }
  const valueAxis = {
    type: 'value' as const,
    axisLabel: { color: chrome.textSecondary, formatter: compact },
    splitLine: { lineStyle: { color: chrome.grid, width: 1, type: 'solid' as const } },
    axisLine: { show: false },
  }
  const lastIndex = data.series.length - 1
  const radius = horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]

  return {
    ...base(
      scheme,
      legend,
      data.series.map((s) => s.name),
    ),
    grid: { top: legend ? 32 : 8, right: 24, bottom: 0, left: 0, containLabel: true },
    tooltip: {
      trigger: 'axis',
      axisPointer: isBar
        ? { type: 'shadow', shadowStyle: { color: chrome.grid, opacity: 0.4 } }
        : { type: 'line', lineStyle: { color: chrome.axis } },
      valueFormatter: value,
      backgroundColor: chrome.surface,
      borderColor: chrome.grid,
      textStyle: { color: chrome.text },
    },
    xAxis: horizontal ? valueAxis : categoryAxis,
    yAxis: horizontal ? { ...categoryAxis, inverse: true } : valueAxis,
    series: data.series.map((s, i) => {
      const color = colors.color(s.name, scheme, s.other)
      if (isBar) {
        return {
          type: 'bar' as const,
          name: s.name,
          data: s.values,
          stack: stacked ? 'total' : undefined,
          barMaxWidth: 24,
          barGap: '8%',
          itemStyle: {
            color,
            // apilado: solo la pieza exterior lleva el extremo redondeado
            borderRadius: !stacked || i === lastIndex ? radius : 0,
            borderColor: chrome.surface,
            borderWidth: stacked ? 1 : 0,
          },
          emphasis: { focus: 'series' as const },
        }
      }
      return {
        type: 'line' as const,
        name: s.name,
        data: s.values,
        stack: stacked ? 'total' : undefined,
        smooth: false,
        connectNulls: false,
        showSymbol: data.categories.length <= MAX_MARKERS,
        symbol: 'circle',
        symbolSize: 8,
        lineStyle: { width: 2, color, cap: 'round' as const, join: 'round' as const },
        itemStyle: { color, borderColor: chrome.surface, borderWidth: 2 },
        areaStyle: kind === 'area' ? { color, opacity: stacked ? 0.25 : 0.1 } : undefined,
        emphasis: { focus: 'series' as const },
      }
    }),
  }
}

export interface LegendItem {
  name: string
  share: string
  color: string
}

/** Entradas de la leyenda de una tarta: nombre, proporción y color (vacía con una porción). */
export function pieLegend(slices: Slice[], scheme: Scheme, colors: SeriesColors): LegendItem[] {
  if (slices.length < 2) return []
  const total = slices.reduce((acc, s) => acc + Math.abs(s.value), 0)
  return slices.map((s) => ({
    name: s.name,
    share: total ? formatShare(Math.abs(s.value) / total) : '',
    color: colors.color(s.name, scheme, s.other),
  }))
}

export function pieOption(
  slices: Slice[],
  valueColumn: { format?: string | null; type: string },
  donut: boolean,
  scheme: Scheme,
  colors: SeriesColors,
): EChartsOption {
  const chrome = CHROME[scheme]
  const value = (v: unknown) => formatValue(v, valueColumn.format, valueColumn.type)
  // La leyenda va en HTML (pieLegend), no en el lienzo: así ocupa varias líneas en tarjetas
  // estrechas en lugar de paginarse, y lleva la proporción de cada porción.
  return {
    ...base(scheme, false, []),
    tooltip: {
      trigger: 'item',
      valueFormatter: value,
      backgroundColor: chrome.surface,
      borderColor: chrome.grid,
      textStyle: { color: chrome.text },
    },
    series: [
      {
        type: 'pie',
        radius: donut ? ['50%', '78%'] : [0, '78%'],
        itemStyle: { borderColor: chrome.surface, borderWidth: 2, borderRadius: 4 },
        label: { show: false },
        labelLine: { show: false },
        data: slices.map((s) => ({
          name: s.name,
          value: s.value,
          itemStyle: { color: colors.color(s.name, scheme, s.other) },
        })),
      },
    ],
  }
}

/** Opciones de ECharts de un componente de gráfico (`null` si no es un gráfico). */
export function buildOption(
  component: DashboardComponent,
  result: ComponentData,
  scheme: Scheme,
  colors: SeriesColors,
): EChartsOption | null {
  const dimensions = component.data?.dimensions ?? []
  const measures = component.data?.measures ?? []
  const options = (component.options ?? {}) as Record<string, unknown>
  switch (component.type) {
    case 'line':
    case 'bar':
    case 'area': {
      const shaped = categorySeries(result, dimensions, measures.length, {
        additive: measures.every((m) => ADDITIVE.has(m.func)),
        measureLabels: measures.map((m) => m.label ?? ''),
      })
      return cartesianOption(
        shaped,
        component.type,
        { stacked: Boolean(options.stacked), horizontal: Boolean(options.horizontal) },
        scheme,
        colors,
      )
    }
    case 'pie': {
      const shaped = toSlices(result, dimensions[0])
      return pieOption(shaped.slices, shaped.valueColumn, Boolean(options.donut), scheme, colors)
    }
    default:
      return null
  }
}
