import {
  Alert,
  Badge,
  Box,
  Button,
  Group,
  Loader,
  Paper,
  ScrollArea,
  SegmentedControl,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core'
import { IconShare, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router'
import {
  type DashboardComponent,
  type DashboardDetail,
  useComponentData,
  useDashboard,
  usePublishDashboard,
} from '../../api/dashboards'
import { errorMessage } from '../../app/errorMessage'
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

/** Componente en su posición de la rejilla. Por ahora, los datos en tabla (los gráficos llegan
 * con los componentes visuales). */
function ComponentCard({
  dashboardId,
  component,
  draft,
}: {
  dashboardId: number
  component: DashboardComponent
  draft: boolean
}) {
  const { t } = useTranslation()
  const position = component.position ?? { x: 0, y: 0, w: 4, h: 4 }
  const data = useComponentData(
    dashboardId,
    component.id,
    {},
    { draft, enabled: component.type !== 'text' },
  )
  return (
    <Paper
      withBorder
      p="sm"
      aria-label={component.title ?? component.id}
      style={{
        gridColumn: `${(position.x ?? 0) + 1} / span ${position.w ?? 4}`,
        gridRow: `${(position.y ?? 0) + 1} / span ${position.h ?? 4}`,
        overflow: 'hidden',
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      {component.title && (
        <Text fw={600} size="sm" mb="xs">
          {component.title}
        </Text>
      )}
      {component.type === 'text' ? (
        <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>
          {component.text}
        </Text>
      ) : data.isPending ? (
        <Loader size="xs" aria-label={t('explorer.loading')} />
      ) : data.error ? (
        <Text c="red" size="sm">
          {errorMessage(data.error, t)}
        </Text>
      ) : (
        <ScrollArea style={{ flex: 1 }}>
          <Table fz="xs" striped>
            <Table.Thead>
              <Table.Tr>
                {data.data.columns.map((c) => (
                  <Table.Th key={c.name}>{c.label ?? c.name}</Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {data.data.rows.map((row, i) => (
                <Table.Tr key={i}>
                  {row.map((value, j) => (
                    <Table.Td key={j}>{value === null ? '—' : String(value)}</Table.Td>
                  ))}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea>
      )}
    </Paper>
  )
}
