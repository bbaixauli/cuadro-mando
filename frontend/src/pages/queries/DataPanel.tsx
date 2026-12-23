import { Alert, Group, Loader, Stack, Table, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../../api/errors'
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
    />
  )
}

/** Primeras filas de un dataset, con la seguridad de datos del usuario, y su descarga. */
export function DatasetPanel({
  datasetId,
  canDownload,
}: {
  datasetId: number | null
  canDownload: boolean
}) {
  const { t, i18n } = useTranslation()
  const rows = useDatasetRows(datasetId, { limit: PREVIEW_ROWS, with_total: true })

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
          <AnalyzeDatasetButton datasetId={datasetId} />
          {canDownload && <DownloadMenu datasetId={datasetId} />}
        </Group>
      </Group>
      <Table.ScrollContainer minWidth={500}>
        <Table striped withTableBorder aria-label={t('downloads.dataTable')}>
          <Table.Thead>
            <Table.Tr>
              {data.columns.map((c) => (
                <Table.Th key={c.name}>{c.label || c.name}</Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {data.rows.map((row, i) => (
              <Table.Tr key={i}>
                {row.map((v, j) => (
                  <Table.Td key={j}>{cell(v)}</Table.Td>
                ))}
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Stack>
  )
}
