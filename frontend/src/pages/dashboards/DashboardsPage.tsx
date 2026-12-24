import {
  ActionIcon,
  Anchor,
  Badge,
  Button,
  Group,
  Loader,
  Menu,
  Modal,
  Stack,
  Table,
  Text,
  Textarea,
  TextInput,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import {
  IconCopy,
  IconDots,
  IconEye,
  IconEyeOff,
  IconPlus,
  IconShare,
  IconSparkles,
  IconTrash,
} from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { useCan } from '../../api/auth'
import {
  type DashboardSummary,
  useCreateDashboard,
  useDashboards,
  useDeleteDashboard,
  useDuplicateDashboard,
  usePublishDashboard,
} from '../../api/dashboards'
import { errorMessage } from '../../app/errorMessage'
import { ShareModal } from '../../components/ShareModal'
import { useLlmStatus } from '../../api/llm'
import { DashboardAssistant } from './DashboardAssistant'
import { PageTitle } from '../../components/PageTitle'
import { FavoriteButton, FavoritesSwitch, FavoriteTh } from '../../components/Favorites'
import { useFavoriteFilter } from '../../api/favorites'

export function DashboardsPage() {
  const { t, i18n } = useTranslation()
  const can = useCan()
  const dashboards = useDashboards()
  const publish = usePublishDashboard()
  const [searchParams] = useSearchParams()
  const [creating, setCreating] = useState(searchParams.has('nuevo'))
  const [assisting, setAssisting] = useState(false)
  const llm = useLlmStatus()
  const [duplicating, setDuplicating] = useState<DashboardSummary | null>(null)
  const [sharing, setSharing] = useState<DashboardSummary | null>(null)
  const [deleting, setDeleting] = useState<DashboardSummary | null>(null)
  const dateFormat = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'short',
    timeStyle: 'short',
  })
  const canCreate = can('dashboards.create')
  const favorites = useFavoriteFilter('dashboard', dashboards.data)

  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('dashboards.title')}</PageTitle>
        {canCreate && (
          <Group gap="xs">
            {llm.data?.use_cases.dashboard && (
              <Button
                variant="default"
                leftSection={<IconSparkles size={16} />}
                onClick={() => setAssisting(true)}
              >
                {t('dashboards.assistant.button')}
              </Button>
            )}
            <Button leftSection={<IconPlus size={16} />} onClick={() => setCreating(true)}>
              {t('dashboards.new')}
            </Button>
          </Group>
        )}
      </Group>
      <Text c="dimmed" size="sm">
        {t('dashboards.intro')}
      </Text>
      {dashboards.isPending && <Loader size="sm" aria-label={t('explorer.loading')} />}
      {dashboards.data?.length === 0 && (
        <Text c="dimmed" ta="center">
          {t('dashboards.empty')}
        </Text>
      )}
      {dashboards.data && dashboards.data.length > 0 && (
        <FavoritesSwitch
          only={favorites.only}
          setOnly={favorites.setOnly}
          empty={favorites.shown?.length === 0}
        />
      )}
      {favorites.shown && favorites.shown.length > 0 && (
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <FavoriteTh />
              <Table.Th>{t('dashboards.name')}</Table.Th>
              <Table.Th>{t('dashboards.status')}</Table.Th>
              <Table.Th>{t('dashboards.owner')}</Table.Th>
              <Table.Th>{t('dashboards.updated')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {favorites.shown.map((dashboard) => {
              const canEdit = dashboard.permissions.includes('edit')
              return (
                <Table.Tr key={dashboard.id}>
                  <Table.Td>
                    <FavoriteButton type="dashboard" id={dashboard.id} name={dashboard.name} />
                  </Table.Td>
                  <Table.Td>
                    <Anchor component={Link} to={`/cuadros/${dashboard.id}`}>
                      {dashboard.name}
                    </Anchor>
                    {dashboard.description && (
                      <Text size="xs" c="dimmed" lineClamp={1}>
                        {dashboard.description}
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>
                    <Group gap={4}>
                      {dashboard.published_at ? (
                        <Badge color="green" variant="light">
                          {t('dashboards.published')}
                        </Badge>
                      ) : (
                        <Badge color="gray" variant="light">
                          {t('dashboards.draft')}
                        </Badge>
                      )}
                      {canEdit && dashboard.published_at && dashboard.unpublished_changes && (
                        <Badge color="yellow" variant="light">
                          {t('dashboards.changes')}
                        </Badge>
                      )}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    {dashboard.system
                      ? t('dashboards.systemOwner')
                      : (dashboard.owner?.display_name ?? dashboard.owner?.username ?? '—')}
                  </Table.Td>
                  <Table.Td>{dateFormat.format(new Date(dashboard.updated_at))}</Table.Td>
                  <Table.Td>
                    {(canEdit || canCreate) && (
                      <Menu position="bottom-end" withinPortal>
                        <Menu.Target>
                          <ActionIcon
                            variant="subtle"
                            aria-label={t('dashboards.actionsFor', { name: dashboard.name })}
                          >
                            <IconDots size={16} />
                          </ActionIcon>
                        </Menu.Target>
                        <Menu.Dropdown>
                          {canCreate && (
                            <Menu.Item
                              leftSection={<IconCopy size={16} />}
                              onClick={() => setDuplicating(dashboard)}
                            >
                              {t('dashboards.duplicate')}
                            </Menu.Item>
                          )}
                          {canEdit && (
                            <>
                              <Menu.Item
                                leftSection={
                                  dashboard.published_at ? (
                                    <IconEyeOff size={16} />
                                  ) : (
                                    <IconEye size={16} />
                                  )
                                }
                                onClick={() =>
                                  publish.mutate({
                                    id: dashboard.id,
                                    publish:
                                      !dashboard.published_at || dashboard.unpublished_changes,
                                  })
                                }
                              >
                                {!dashboard.published_at || dashboard.unpublished_changes
                                  ? t('dashboards.publish')
                                  : t('dashboards.unpublish')}
                              </Menu.Item>
                              <Menu.Item
                                leftSection={<IconShare size={16} />}
                                onClick={() => setSharing(dashboard)}
                              >
                                {t('dashboards.share')}
                              </Menu.Item>
                              {!dashboard.system && (
                                <Menu.Item
                                  leftSection={<IconTrash size={16} />}
                                  color="red"
                                  onClick={() => setDeleting(dashboard)}
                                >
                                  {t('dashboards.delete')}
                                </Menu.Item>
                              )}
                            </>
                          )}
                        </Menu.Dropdown>
                      </Menu>
                    )}
                  </Table.Td>
                </Table.Tr>
              )
            })}
          </Table.Tbody>
        </Table>
      )}

      <NameModal
        opened={creating}
        title={t('dashboards.new')}
        onClose={() => setCreating(false)}
        mode="create"
      />
      <NameModal
        opened={duplicating !== null}
        title={t('dashboards.duplicateTitle', { name: duplicating?.name ?? '' })}
        onClose={() => setDuplicating(null)}
        mode="duplicate"
        source={duplicating}
      />
      {sharing && (
        <ShareModal
          objectType="dashboard"
          objectId={sharing.id}
          name={sharing.name}
          opened
          onClose={() => setSharing(null)}
        />
      )}
      <DeleteDashboardModal dashboard={deleting} onClose={() => setDeleting(null)} />
      {assisting && <DashboardAssistant opened onClose={() => setAssisting(false)} />}
    </Stack>
  )
}

function NameModal({
  opened,
  title,
  onClose,
  mode,
  source,
}: {
  opened: boolean
  title: string
  onClose: () => void
  mode: 'create' | 'duplicate'
  source?: DashboardSummary | null
}) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const create = useCreateDashboard()
  const duplicate = useDuplicateDashboard()
  const mutation = mode === 'create' ? create : duplicate
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')

  const close = () => {
    setName('')
    setDescription('')
    create.reset()
    duplicate.reset()
    onClose()
  }
  const done = (created: { id: number }) => {
    notifications.show({
      color: 'green',
      message: mode === 'create' ? t('dashboards.created') : t('dashboards.duplicated'),
    })
    close()
    void navigate(`/cuadros/${created.id}/editar`)
  }

  return (
    <Modal opened={opened} onClose={close} title={title}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (mode === 'create') {
            create.mutate({ name, description: description || null }, { onSuccess: done })
          } else if (source) {
            duplicate.mutate({ id: source.id, name }, { onSuccess: done })
          }
        }}
      >
        <Stack>
          <TextInput
            label={t('dashboards.name')}
            required
            maxLength={200}
            value={name}
            onChange={(e) => setName(e.currentTarget.value)}
            data-autofocus
          />
          {mode === 'create' && (
            <Textarea
              label={t('dashboards.description')}
              maxLength={1000}
              value={description}
              onChange={(e) => setDescription(e.currentTarget.value)}
            />
          )}
          {mutation.error && <Text c="red">{errorMessage(mutation.error, t)}</Text>}
          <Group justify="flex-end">
            <Button variant="default" onClick={close}>
              {t('common.cancel')}
            </Button>
            <Button type="submit" loading={mutation.isPending} disabled={!name.trim()}>
              {mode === 'create' ? t('dashboards.create') : t('dashboards.duplicate')}
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  )
}

export function DeleteDashboardModal({
  dashboard,
  onClose,
  onDeleted,
}: {
  dashboard: Pick<DashboardSummary, 'id' | 'name'> | null
  onClose: () => void
  onDeleted?: () => void
}) {
  const { t } = useTranslation()
  const remove = useDeleteDashboard()
  return (
    <Modal opened={dashboard !== null} onClose={onClose} title={t('dashboards.deleteTitle')}>
      <Stack>
        <Text>{t('dashboards.deleteConfirm', { name: dashboard?.name ?? '' })}</Text>
        {remove.error && <Text c="red">{errorMessage(remove.error, t)}</Text>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button
            color="red"
            loading={remove.isPending}
            onClick={() =>
              dashboard &&
              remove.mutate(dashboard.id, {
                onSuccess: () => {
                  notifications.show({ color: 'green', message: t('dashboards.deleted') })
                  onClose()
                  onDeleted?.()
                },
              })
            }
          >
            {t('dashboards.delete')}
          </Button>
        </Group>
      </Stack>
    </Modal>
  )
}
