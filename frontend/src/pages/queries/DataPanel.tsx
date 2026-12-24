import { Alert, Group, Loader, Select, Stack, Table, Text } from '@mantine/core'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../../api/errors'
import { useDatasetSnapshots } from '../../api/datasets'
import { useDatasetRows } from '../../api/exports'
import { AnalyzeDatasetButton } from '../../components/AnalysisModal'
import type { QueryDetail } from '../../api/savedQueries'
import { errorMessage } from '../../app/errorMessage'
import { DownloadMenu } from '../../components/DownloadMenu'

const PREVIEW_ROWS = 100

function cell(value: unknown) {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'boolean') return value ? '✓' : '✗'
  return String(value)
}

/** Datos del último snapshot de la consulta (sin volver a la fuente) y su descarga. */
export function DataPanel({ query }: { query: QueryDetail }) {
  return (
    <DatasetPanel
      datasetId={query.dataset_id}
      canDownload={query.permissions.includes('download')}
      history
    />
  )
}

/** Primeras filas de un dataset, con la seguridad de datos del usuario, y su descarga. */
export function DatasetPanel({
  datasetId,
  canDownload,
  history = false,
}: {
  datasetId: number | null
  canDownload: boolean
  /** Permite elegir un resultado anterior de los que se conservan. */
  history?: boolean
}) {
  const { t, i18n } = useTranslation()
  const [snapshotId, setSnapshotId] = useState<number | null>(null)
  const rows = useDatasetRows(datasetId, { limit: PREVIEW_ROWS, with_total: true }, snapshotId)

  if (datasetId === null || (rows.error instanceof ApiError && rows.error.status === 409)) {
    return <Text c="dimmed">{t('downloads.noData')}</Text>
  }
  if (rows.isPending) return <Loader size="sm" aria-label={t('schedule.loading')} />
  if (rows.error instanceof ApiError && rows.error.code === 'data_policy') {
    return (
      <Alert color="blue">{t('downloads.aggregatedOnly', { columns: rows.error.message })}</Alert>
    )
  }
  if (rows.error) return <Alert color="red">{errorMessage(rows.error, t)}</Alert>
  const data = rows.data
  const number = new Intl.NumberFormat(i18n.language)

  return (
    <Stack>
      <Group justify="space-between">
        <Text size="sm" c="dimmed">
          {t('downloads.snapshot', {
            date: data.snapshot_finished_at
              ? new Date(data.snapshot_finished_at).toLocaleString(i18n.language)
              : '—',
            rows: number.format(data.total ?? data.rows.length),
          })}
          {(data.total ?? 0) > data.rows.length &&
            ` ${t('downloads.showing', { count: data.rows.length })}`}
        </Text>
        <Group gap="xs">
          {history && (
            <SnapshotSelect datasetId={datasetId} value={snapshotId} onChange={setSnapshotId} />
          )}
          {/* El análisis con el LLM es siempre del último resultado. */}
          {snapshotId === null && <AnalyzeDatasetButton datasetId={datasetId} />}
          {canDownload && <DownloadMenu datasetId={datasetId} snapshotId={snapshotId} />}
        </Group>
      </Group>
      {snapshotId !== null && <Alert color="yellow">{t('downloads.history.viewing')}</Alert>}
      <ResultTable columns={data.columns} rows={data.rows} label={t('downloads.dataTable')} />
    </Stack>
  )
}

/** Tabla con las filas de un resultado (cabeceras con la etiqueta de cada columna). */
export function ResultTable({
  columns,
  rows,
  label,
}: {
  columns: { name: string; label?: string | null }[]
  rows: unknown[][]
  label: string
}) {
  return (
    <Table.ScrollContainer minWidth={500}>
      <Table striped withTableBorder aria-label={label}>
        <Table.Thead>
          <Table.Tr>
            {columns.map((c) => (
              <Table.Th key={c.name}>{c.label || c.name}</Table.Th>
            ))}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((row, i) => (
            <Table.Tr key={i}>
              {row.map((v, j) => (
                <Table.Td key={j}>{cell(v)}</Table.Td>
              ))}
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  )
}

/** Selector del resultado que se ve: el último o uno anterior de los que se conservan. */
function SnapshotSelect({
  datasetId,
  value,
  onChange,
}: {
  datasetId: number
  value: number | null
  onChange: (snapshotId: number | null) => void
}) {
  const { t, i18n } = useTranslation()
  const snapshots = useDatasetSnapshots(datasetId)
  const kept = (snapshots.data ?? []).filter((s) => s.status === 'success')
  if (kept.length < 2) return null
  const number = new Intl.NumberFormat(i18n.language)
  const options = kept.map((s, i) => {
    const date = new Date(s.started_at).toLocaleString(i18n.language)
    const reasons = (s.retention ?? []).map((r) => t(`schedule.retention.reasons.${r}`)).join(', ')
    return {
      value: i === 0 ? 'latest' : String(s.id),
      label:
        i === 0
          ? t('downloads.history.latest', { date })
          : t('downloads.history.option', {
              date,
              rows: number.format(s.row_count ?? 0),
              reasons,
            }),
    }
  })
  return (
    <Select
      aria-label={t('downloads.history.label')}
      data={options}
      value={value === null ? 'latest' : String(value)}
      onChange={(v) => onChange(v === null || v === 'latest' ? null : Number(v))}
      allowDeselect={false}
      w={330}
      comboboxProps={{ withinPortal: true }}
    />
  )
}
