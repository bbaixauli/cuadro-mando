import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Group,
  Loader,
  Menu,
  SegmentedControl,
  Stack,
  Text,
  Title,
  Tooltip,
} from '@mantine/core'
import { useFullscreenElement } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import {
  IconDownload,
  IconMaximize,
  IconMinimize,
  IconPencil,
  IconRefresh,
  IconSparkles,
  IconShare,
  IconTrash,
} from '@tabler/icons-react'
import { type UseQueryResult, useQueries } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLlmStatus } from '../../api/llm'
import { AnalysisModal } from '../../components/AnalysisModal'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import {
  type ComponentData,
  componentDataOptions,
  type DashboardComponent,
  type DashboardDetail,
  useDashboard,
  useExportComponent,
  usePublishDashboard,
  useRefreshDashboardData,
} from '../../api/dashboards'
import { useDatasets } from '../../api/datasets'
import type { ExportFormat } from '../../api/exports'
import { errorMessage } from '../../app/errorMessage'
import { ChartWidget } from '../../charts/ChartWidget'
import { SeriesColorsProvider } from '../../charts/colors'
import { formatValue } from '../../charts/format'
import { ShareModal } from '../../components/ShareModal'
import { NotFoundPage } from '../NotFoundPage'
import { DeleteDashboardModal } from './DashboardsPage'
import { FilterBar } from './filters/FilterBar'
import {
  differsFromInitial,
  type FilterValues,
  initialValues,
  valuesFor,
  valuesFromParams,
  valuesToParams,
} from './filters/values'
import { PageTitle } from '../../components/PageTitle'
import { FavoriteButton } from '../../components/Favorites'

/** Parámetro de la URL con el intervalo de actualización automática, en minutos. */
const REFRESH_PARAM = 'actualizar'
const REFRESH_MINUTES = [1, 5, 15, 60] as const
const EXPORT_FORMATS: [ExportFormat, string][] = [
  ['csv', 'CSV'],
  ['xlsx', 'Excel'],
  ['json', 'JSON'],
]

export function DashboardPage() {
  const { t } = useTranslation()
  const id = Number(useParams().id)
  const [draft, setDraft] = useState(false)
  const dashboard = useDashboard(id, draft)
  if (dashboard.isPending) return <Loader size="sm" aria-label={t('explorer.loading')} />
  if (dashboard.error) {
    if ('status' in dashboard.error && dashboard.error.status === 404) return <NotFoundPage />
    return <Alert color="red">{errorMessage(dashboard.error, t)}</Alert>
  }
  return <DashboardView dashboard={dashboard.data} draft={draft} onDraft={setDraft} />
}

function DashboardView({
  dashboard,
  draft,
  onDraft,
}: {
  dashboard: DashboardDetail
  draft: boolean
  onDraft: (draft: boolean) => void
}) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const publish = usePublishDashboard()
  const refresh = useRefreshDashboardData(dashboard.id)
  const datasets = useDatasets()
  const exporter = useExportComponent()
  const [sharing, setSharing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const fullscreen = useFullscreenElement<HTMLDivElement>()
  const llm = useLlmStatus()
  const [analyzing, setAnalyzing] = useState(false)
  const canEdit = dashboard.permissions.includes('edit')
  const { spec } = dashboard

  // Los valores de los filtros y la actualización automática viven en la URL: se comparten.
  const [params, setParams] = useSearchParams()
  const values = valuesFromParams(spec.filters, params)
  const setValues = (next: FilterValues) =>
    setParams((p) => valuesToParams(spec.filters, next, p), { replace: true })
  const refreshMinutes = REFRESH_MINUTES.find((m) => String(m) === params.get(REFRESH_PARAM))
  const setRefresh = (minutes: number | null) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p)
        if (minutes) next.set(REFRESH_PARAM, String(minutes))
        else next.delete(REFRESH_PARAM)
        return next
      },
      { replace: true },
    )

  const withData = spec.components.filter((c) => c.type !== 'text')
  const queries = useQueries({
    queries: withData.map((c) =>
      componentDataOptions(dashboard.id, c.id, valuesFor(spec, c.id, values), {
        draft: dashboard.draft,
        refetchInterval: refreshMinutes ? refreshMinutes * 60_000 : false,
      }),
    ),
  })
  const byComponent = new Map(withData.map((c, i) => [c.id, queries[i]]))
  const snapshots = queries
    .map((q) => q.data?.snapshot_finished_at)
    .filter((s): s is string => Boolean(s))
    .sort()
  const fetching = queries.some((q) => q.isFetching)
  const downloadable = new Set(
    (datasets.data ?? []).filter((d) => d.permissions.includes('download')).map((d) => d.id),
  )

  const download = (component: DashboardComponent, format: ExportFormat) =>
    exporter.mutate(
      {
        dashboardId: dashboard.id,
        componentId: component.id,
        draft: dashboard.draft,
        values: valuesFor(spec, component.id, values),
        format,
      },
      {
        onError: (error) => notifications.show({ color: 'red', message: errorMessage(error, t) }),
      },
    )

  const fullscreenLabel = fullscreen.fullscreen
    ? t('dashboards.viewer.exitFullscreen')
    : t('dashboards.viewer.fullscreen')

  return (
    <Stack>
      <Group justify="space-between" align="flex-start">
        <div>
          <Group gap="xs">
            <PageTitle>{dashboard.name}</PageTitle>
            <FavoriteButton type="dashboard" id={dashboard.id} name={dashboard.name} />
            {dashboard.draft && <Badge variant="light">{t('dashboards.draft')}</Badge>}
          </Group>
          {dashboard.description && (
            <Text size="sm" c="dimmed">
              {dashboard.description}
            </Text>
          )}
        </div>
        {canEdit && (
          <Group gap="xs">
            {dashboard.published_at && (
              <SegmentedControl
                size="xs"
                value={draft ? 'draft' : 'published'}
                onChange={(v) => onDraft(v === 'draft')}
                data={[
                  { value: 'published', label: t('dashboards.published') },
                  { value: 'draft', label: t('dashboards.draft') },
                ]}
              />
            )}
            {(!dashboard.published_at || dashboard.unpublished_changes) && (
              <Button
                loading={publish.isPending}
                onClick={() => publish.mutate({ id: dashboard.id, publish: true })}
              >
                {t('dashboards.publish')}
              </Button>
            )}
            <Button
              variant="default"
              leftSection={<IconPencil size={16} />}
              component={Link}
              to={`/cuadros/${dashboard.id}/editar`}
            >
              {t('dashboards.edit')}
            </Button>
            <Button
              variant="default"
              leftSection={<IconShare size={16} />}
              onClick={() => setSharing(true)}
            >
              {t('dashboards.share')}
            </Button>
            {!dashboard.system && (
              <Button
                variant="default"
                color="red"
                leftSection={<IconTrash size={16} />}
                onClick={() => setDeleting(true)}
              >
                {t('dashboards.delete')}
              </Button>
            )}
          </Group>
        )}
      </Group>

      {/* Lo que se ve a pantalla completa: barra de herramientas, filtros y componentes. */}
      <Box
        ref={fullscreen.ref}
        bg="var(--mantine-color-body)"
        p={fullscreen.fullscreen ? 'md' : 0}
        style={fullscreen.fullscreen ? { overflow: 'auto' } : undefined}
      >
        <Stack gap="sm">
          <Group justify="space-between" gap="xs">
            {fullscreen.fullscreen ? (
              <Title order={2} size="h3">
                {dashboard.name}
              </Title>
            ) : (
              <span />
            )}
            <Group gap="xs">
              <SnapshotInfo snapshots={snapshots} />
              <Menu position="bottom-end">
                <Menu.Target>
                  <Button
                    size="xs"
                    variant={refreshMinutes ? 'light' : 'subtle'}
                    aria-label={t('dashboards.viewer.autoRefresh')}
                  >
                    {refreshMinutes
                      ? t('dashboards.viewer.every', { count: refreshMinutes })
                      : t('dashboards.viewer.manual')}
                  </Button>
                </Menu.Target>
                <Menu.Dropdown>
                  <Menu.Label>{t('dashboards.viewer.autoRefresh')}</Menu.Label>
                  <Menu.Item onClick={() => setRefresh(null)}>
                    {t('dashboards.viewer.manual')}
                  </Menu.Item>
                  {REFRESH_MINUTES.map((m) => (
                    <Menu.Item key={m} onClick={() => setRefresh(m)}>
                      {t('dashboards.viewer.every', { count: m })}
                    </Menu.Item>
                  ))}
                </Menu.Dropdown>
              </Menu>
              {llm.data?.use_cases.analysis && !fullscreen.fullscreen && (
                <Tooltip label={t('analysis.open')}>
                  <ActionIcon
                    variant="default"
                    size="lg"
                    aria-label={t('analysis.open')}
                    onClick={() => setAnalyzing(true)}
                  >
                    <IconSparkles size={18} />
                  </ActionIcon>
                </Tooltip>
              )}
              <Tooltip label={t('dashboards.viewer.refresh')}>
                <ActionIcon
                  variant="default"
                  size="lg"
                  aria-label={t('dashboards.viewer.refresh')}
                  loading={fetching}
                  onClick={() => void refresh()}
                >
                  <IconRefresh size={18} />
                </ActionIcon>
              </Tooltip>
              <Tooltip label={fullscreenLabel}>
                <ActionIcon
                  variant="default"
                  size="lg"
                  aria-label={fullscreenLabel}
                  onClick={() => void fullscreen.toggle()}
                >
                  {fullscreen.fullscreen ? <IconMinimize size={18} /> : <IconMaximize size={18} />}
                </ActionIcon>
              </Tooltip>
            </Group>
          </Group>

          {analyzing && (
            <AnalysisModal
              target={{ kind: 'dashboard', id: dashboard.id, values, draft: dashboard.draft }}
              title={dashboard.name}
              opened
              onClose={() => setAnalyzing(false)}
            />
          )}

          <FilterBar
            filters={spec.filters}
            values={values}
            onChange={(id, value) => setValues({ ...values, [id]: value })}
            origin={(f) => ({ dashboardId: dashboard.id, filterId: f.id, draft: dashboard.draft })}
            onReset={
              differsFromInitial(spec.filters, values)
                ? () => setValues(initialValues(spec.filters))
                : undefined
            }
          />

          {spec.components.length === 0 ? (
            <Text c="dimmed" ta="center">
              {t('dashboards.noComponents')}
            </Text>
          ) : (
            <SeriesColorsProvider>
              <Box
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(12, minmax(0, 1fr))',
                  gridAutoRows: `${spec.row_height ?? 60}px`,
                  gap: 'var(--mantine-spacing-sm)',
                }}
              >
                {spec.components.map((component) => (
                  <ComponentCard
                    key={component.id}
                    component={component}
                    query={byComponent.get(component.id)}
                    downloads={
                      component.data && downloadable.has(component.data.dataset_id)
                        ? (format) => download(component, format)
                        : undefined
                    }
                  />
                ))}
              </Box>
            </SeriesColorsProvider>
          )}
        </Stack>
      </Box>

      {sharing && (
        <ShareModal
          objectType="dashboard"
          objectId={dashboard.id}
          name={dashboard.name}
          opened
          onClose={() => setSharing(false)}
        />
      )}
      <DeleteDashboardModal
        dashboard={deleting ? dashboard : null}
        onClose={() => setDeleting(false)}
        onDeleted={() => void navigate('/cuadros')}
      />
    </Stack>
  )
}

/** Fecha de los datos: la del snapshot de los datasets (o el intervalo si hay varios). */
function SnapshotInfo({ snapshots }: { snapshots: string[] }) {
  const { t } = useTranslation()
  const first = snapshots[0]
  const last = snapshots.at(-1)
  if (!first || !last) return null
  const from = formatValue(first, 'datetime')
  const to = formatValue(last, 'datetime')
  const text =
    from === to
      ? t('dashboards.viewer.dataOf', { date: to })
      : t('dashboards.viewer.dataBetween', { from, to })
  return (
    <Tooltip label={t('dashboards.viewer.snapshotHelp')} multiline w={280}>
      <Text size="xs" c="dimmed" tabIndex={0}>
        {text}
      </Text>
    </Tooltip>
  )
}

/** Componente en su posición de la rejilla, con sus datos y su menú de descarga. */
function ComponentCard({
  component,
  query,
  downloads,
}: {
  component: DashboardComponent
  query: UseQueryResult<ComponentData> | undefined
  downloads?: (format: ExportFormat) => void
}) {
  const { t } = useTranslation()
  const position = component.position ?? { x: 0, y: 0, w: 4, h: 4 }
  const name = component.title || component.id
  return (
    <div
      style={{
        gridColumn: `${(position.x ?? 0) + 1} / span ${position.w ?? 4}`,
        gridRow: `${(position.y ?? 0) + 1} / span ${position.h ?? 4}`,
        minWidth: 0,
      }}
    >
      <ChartWidget
        component={component}
        result={query?.data}
        loading={query?.isPending}
        fetching={query ? query.isFetching && !query.isPending : false}
        error={query?.error}
        actions={
          downloads && (
            <Menu position="bottom-end">
              <Menu.Target>
                <ActionIcon
                  variant="subtle"
                  size="sm"
                  aria-label={t('dashboards.viewer.download', { name })}
                >
                  <IconDownload size={16} />
                </ActionIcon>
              </Menu.Target>
              <Menu.Dropdown>
                <Menu.Label>{t('dashboards.viewer.downloadAs')}</Menu.Label>
                {EXPORT_FORMATS.map(([format, label]) => (
                  <Menu.Item key={format} onClick={() => downloads(format)}>
                    {label}
                  </Menu.Item>
                ))}
              </Menu.Dropdown>
            </Menu>
          )
        }
      />
    </div>
  )
}
