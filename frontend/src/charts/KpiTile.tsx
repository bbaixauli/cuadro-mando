import { Group, Stack, Text } from '@mantine/core'
import { IconArrowDownRight, IconArrowRight, IconArrowUpRight } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import { formatChange, formatValue, relativeChange } from './format'
import { CATEGORICAL, chromeFor, type Scheme } from './palette'
import type { Kpi } from './shape'

export interface KpiOptions {
  /** Subir es bueno (verde) o malo (rojo). Por defecto, bueno. */
  upIsGood?: boolean
}

/**
 * Indicador: valor destacado y, si tiene dimensión, variación frente al periodo anterior (signo,
 * flecha y texto, no solo color) y línea de tendencia con el último punto resaltado.
 */
export function KpiTile({
  data,
  scheme,
  options = {},
}: {
  data: Kpi
  scheme: Scheme
  options?: KpiOptions
}) {
  const { t } = useTranslation()
  const chrome = chromeFor(scheme)
  const { valueColumn } = data
  const change = relativeChange(data.value, data.previous)
  const upIsGood = options.upIsGood ?? true
  const good = change !== null && change !== 0 && change > 0 === upIsGood
  const Arrow =
    change === null || change === 0
      ? IconArrowRight
      : change > 0
        ? IconArrowUpRight
        : IconArrowDownRight
  const color =
    change === null || change === 0 ? chrome.textSecondary : good ? chrome.good : chrome.bad

  return (
    // Tamaño del valor según el ancho de la tarjeta (consultas de contenedor), sin recortes.
    <Stack gap={4} justify="center" h="100%" style={{ containerType: 'inline-size' }}>
      <Text
        fw={600}
        lh={1.1}
        style={{ fontSize: 'clamp(1.25rem, 15cqi, 2.5rem)', whiteSpace: 'nowrap' }}
        title={formatValue(data.value, valueColumn.format, valueColumn.type)}
      >
        {formatValue(data.value, valueColumn.format, valueColumn.type, {
          compact: Math.abs(data.value ?? 0) >= 1_000_000,
        })}
      </Text>
      {data.currentLabel && (
        <Text size="xs" c="dimmed">
          {data.currentLabel}
        </Text>
      )}
      {change !== null && (
        <Group gap={4} wrap="nowrap">
          <Arrow size={16} color={color} aria-hidden />
          <Text size="sm" fw={600} style={{ color }}>
            {formatChange(change)}
          </Text>
          <Text size="xs" c="dimmed">
            {t('charts.versus', { period: data.previousLabel ?? '' })}
          </Text>
        </Group>
      )}
      {data.trend.length > 1 && <Sparkline values={data.trend} scheme={scheme} />}
    </Stack>
  )
}

const WIDTH = 120
const HEIGHT = 28
const PAD = 5

/** Línea de tendencia mínima (decorativa: el valor y la variación ya están en texto). */
export function Sparkline({ values, scheme }: { values: (number | null)[]; scheme: Scheme }) {
  const chrome = chromeFor(scheme)
  const present = values.filter((v): v is number => v !== null)
  if (present.length < 2) return null
  const min = Math.min(...present)
  const max = Math.max(...present)
  const span = max - min || 1
  const x = (i: number) => PAD + (i * (WIDTH - 2 * PAD)) / (values.length - 1)
  const y = (v: number) => HEIGHT - PAD - ((v - min) * (HEIGHT - 2 * PAD)) / span
  const points = values
    .map((v, i) => (v === null ? null : `${x(i).toFixed(1)},${y(v).toFixed(1)}`))
    .filter(Boolean)
    .join(' ')
  const last = values.length - 1
  const lastValue = values[last]
  return (
    <svg width={WIDTH} height={HEIGHT} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden>
      <polyline
        points={points}
        fill="none"
        stroke={chrome.axis}
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {lastValue !== null && lastValue !== undefined && (
        <circle
          cx={x(last)}
          cy={y(lastValue)}
          r={4}
          fill={CATEGORICAL[scheme][0]}
          stroke={chrome.surface}
          strokeWidth={2}
        />
      )}
    </svg>
  )
}
