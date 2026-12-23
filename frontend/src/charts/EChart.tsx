import { BarChart, LineChart, PieChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { SVGRenderer } from 'echarts/renderers'
import type { EChartsOption } from 'echarts'
import { useEffect, useRef } from 'react'

echarts.use([
  BarChart,
  LineChart,
  PieChart,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  SVGRenderer,
])

/**
 * Gráfico de ECharts que ocupa su contenedor y se redimensiona con él. Es una figura con nombre
 * accesible (`label`); los datos están en la vista de tabla del componente.
 */
export function EChart({ option, label }: { option: EChartsOption; label: string }) {
  const ref = useRef<HTMLElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)

  useEffect(() => {
    const element = ref.current
    if (!element) return
    const instance = echarts.init(element, null, { renderer: 'svg' })
    chart.current = instance
    const observer = new ResizeObserver(() => instance.resize())
    observer.observe(element)
    return () => {
      observer.disconnect()
      instance.dispose()
      chart.current = null
    }
  }, [])

  useEffect(() => {
    chart.current?.setOption(option, { notMerge: true })
  }, [option])

  return (
    <figure
      ref={ref}
      aria-label={label}
      style={{ width: '100%', height: '100%', minHeight: 0, margin: 0 }}
    />
  )
}
