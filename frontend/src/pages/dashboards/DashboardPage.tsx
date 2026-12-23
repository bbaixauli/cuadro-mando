import {
  Alert,
  Badge,
  Box,
  Button,
  Group,
  Loader,
  SegmentedControl,
  Stack,
  Text,
  Title,
} from '@mantine/core'
import { IconPencil, IconShare, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router'
import {
  type DashboardComponent,
  type DashboardDetail,
  useComponentData,
  useDashboard,
  usePublishDashboard,
} from '../../api/dashboards'
import { errorMessage } from '../../app/errorMessage'
import { ChartWidget } from '../../charts/ChartWidget'
import { SeriesColorsProvider } from '../../charts/colors'
import { ShareModal } from '../../components/ShareModal'
import { NotFoundPage } from '../NotFoundPage'
import { DeleteDashboardModal } from './DashboardsPage'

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
  const [sharing, setSharing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const canEdit = dashboard.permissions.includes('edit')
  const { spec } = dashboard

  return (
    <Stack>
      <Group justify="space-between" align="flex-start">
        <div>
          <Group gap="xs">
            <Title order={2}>{dashboard.name}</Title>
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
            <Button
              variant="default"
              color="red"
              leftSection={<IconTrash size={16} />}
              onClick={() => setDeleting(true)}
            >
              {t('dashboards.delete')}
            </Button>
          </Group>
        )}
      </Group>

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
                dashboardId={dashboard.id}
                component={component}
                draft={dashboard.draft}
              />
            ))}
          </Box>
        </SeriesColorsProvider>
      )}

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

/** Componente en su posición de la rejilla, con sus datos. */
function ComponentCard({
  dashboardId,
  component,
  draft,
}: {
  dashboardId: number
  component: DashboardComponent
  draft: boolean
}) {
  const position = component.position ?? { x: 0, y: 0, w: 4, h: 4 }
  const data = useComponentData(
    dashboardId,
    component.id,
    {},
    { draft, enabled: component.type !== 'text' },
  )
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
        result={data.data}
        loading={component.type !== 'text' && data.isPending}
        fetching={data.isFetching && !data.isPending}
        error={data.error}
      />
    </div>
  )
}
