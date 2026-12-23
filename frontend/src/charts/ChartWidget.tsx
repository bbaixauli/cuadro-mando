import {
  ActionIcon,
  Box,
  Center,
  Group,
  Loader,
  Paper,
  ScrollArea,
  Stack,
  Text,
  Tooltip,
  useComputedColorScheme,
} from '@mantine/core'
import { IconAlertTriangle, IconChartBar, IconDatabaseOff, IconTable } from '@tabler/icons-react'
import { type ReactNode, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ComponentData, DashboardComponent } from '../api/dashboards'
import { errorMessage } from '../app/errorMessage'
import { ADDITIVE } from './options'
import { useSeriesColors } from './seriesColors'
import { DataTable } from './DataTable'
import { EChart } from './EChart'
import { KpiTile } from './KpiTile'
import { MarkdownText } from './MarkdownText'
import { buildOption } from './options'
import type { Scheme } from './palette'
import { PivotTable } from './PivotTable'
import { kpi, pivot } from './shape'

const CHARTS = new Set(['line', 'bar', 'area', 'pie'])

export interface ChartWidgetProps {
  component: DashboardComponent
  result?: ComponentData
  /** Primera carga (sin datos que mostrar todavía). */
  loading?: boolean
  /** Recarga con datos anteriores: se mantienen atenuados, sin saltos. */
  fetching?: boolean
  error?: unknown
  /** Aviso en lugar de los datos (p. ej., componente sin terminar de configurar). */
  notice?: string
  /** Acciones extra en la cabecera (editor). */
  actions?: ReactNode
}

/**
 * Componente de un cuadro de mando en su tarjeta: título, estados de carga, vacío y error, y el
 * cambio a vista de tabla en los gráficos (los datos siempre se pueden leer sin el gráfico).
 */
export function ChartWidget({
  component,
  result,
  loading,
  fetching,
  error,
  notice,
  actions,
}: ChartWidgetProps) {
  const { t } = useTranslation()
  const [asTable, setAsTable] = useState(false)
  const isChart = CHARTS.has(component.type)
  const title = component.title || ''

  let body: ReactNode
  if (component.type === 'text') {
    body = (
      <ScrollArea h="100%">
        <MarkdownText text={component.text ?? ''} />
      </ScrollArea>
    )
  } else if (notice) {
    body = (
      <Center h="100%">
        <Text size="sm" c="dimmed" ta="center">
          {notice}
        </Text>
      </Center>
    )
  } else if (loading) {
    body = (
      <Center h="100%">
        <Loader size="sm" aria-label={t('charts.loading')} />
      </Center>
    )
  } else if (error) {
    body = (
      <Center h="100%">
        <Group gap="xs" wrap="nowrap" role="alert">
          <IconAlertTriangle size={18} color="var(--mantine-color-red-6)" aria-hidden />
          <Text size="sm" c="red">
            {errorMessage(error, t)}
          </Text>
        </Group>
      </Center>
    )
  } else if (!result || result.rows.length === 0) {
    body = (
      <Center h="100%">
        <Stack gap={4} align="center">
          <IconDatabaseOff size={20} color="var(--mantine-color-dimmed)" aria-hidden />
          <Text size="sm" c="dimmed">
            {t('charts.empty')}
          </Text>
        </Stack>
      </Center>
    )
  } else if (asTable && isChart) {
    body = (
      <ScrollArea h="100%">
        <DataTable result={result} label={t('charts.tableOf', { title: title || component.id })} />
      </ScrollArea>
    )
  } else {
    body = <Visualization component={component} result={result} />
  }

  return (
    <Paper
      withBorder
      p="sm"
      h="100%"
      aria-label={title || undefined}
      component="section"
      style={{ display: 'flex', flexDirection: 'column', overflow: 'hidden' }}
    >
      {(title || actions || isChart) && (
        <Group justify="space-between" wrap="nowrap" gap="xs" mb={4}>
          <Text fw={600} size="sm" truncate>
            {title}
          </Text>
          <Group gap={2} wrap="nowrap">
            {isChart && result && result.rows.length > 0 && !error && (
              <Tooltip label={asTable ? t('charts.showChart') : t('charts.showTable')}>
                <ActionIcon
                  variant="subtle"
                  size="sm"
                  aria-label={asTable ? t('charts.showChart') : t('charts.showTable')}
                  aria-pressed={asTable}
                  onClick={() => setAsTable((v) => !v)}
                >
                  {asTable ? <IconChartBar size={16} /> : <IconTable size={16} />}
                </ActionIcon>
              </Tooltip>
            )}
            {actions}
          </Group>
        </Group>
      )}
      <Box
        style={{
          flex: 1,
          minHeight: 0,
          opacity: fetching ? 0.5 : 1,
          transition: 'opacity 150ms',
        }}
        aria-busy={fetching || loading || undefined}
      >
        {body}
      </Box>
    </Paper>
  )
}

function Visualization({
  component,
  result,
}: {
  component: DashboardComponent
  result: ComponentData
}) {
  const { t } = useTranslation()
  const scheme: Scheme = useComputedColorScheme('light')
  const colors = useSeriesColors()
  const data = component.data!
  const dimensions = data.dimensions ?? []
  const measures = data.measures ?? []
  const options = (component.options ?? {}) as Record<string, unknown>
  const additive = measures.every((m) => ADDITIVE.has(m.func))
  const label = component.title || component.id

  const option = useMemo(
    () => buildOption(component, result, scheme, colors),
    [component, result, scheme, colors],
  )

  if (option) return <EChart option={option} label={t('charts.chartOf', { title: label })} />
  if (component.type === 'kpi') {
    return (
      <KpiTile
        data={kpi(result, dimensions)}
        scheme={scheme}
        options={{ upIsGood: options.up_is_good !== false }}
      />
    )
  }
  if (component.type === 'pivot') {
    return (
      <ScrollArea h="100%">
        <PivotTable
          data={pivot(result, dimensions, measures.length, additive)}
          label={t('charts.tableOf', { title: label })}
        />
      </ScrollArea>
    )
  }
  return (
    <ScrollArea h="100%">
      <DataTable result={result} label={t('charts.tableOf', { title: label })} />
    </ScrollArea>
  )
}
