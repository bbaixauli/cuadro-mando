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
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconDots, IconPlus, IconShare, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { useCan } from '../../api/auth'
import { type QuerySummary, useDeleteQuery, useSavedQueries } from '../../api/savedQueries'
import { ShareModal } from '../../components/ShareModal'
import { PageTitle } from '../../components/PageTitle'
import { FavoriteButton, FavoritesSwitch, FavoriteTh } from '../../components/Favorites'
import { useFavoriteFilter } from '../../api/favorites'

export function QueriesPage() {
  const { t, i18n } = useTranslation()
  const can = useCan()
  const queries = useSavedQueries()
  const remove = useDeleteQuery()
  const [sharing, setSharing] = useState<QuerySummary | null>(null)
  const [deleting, setDeleting] = useState<QuerySummary | null>(null)
  const favorites = useFavoriteFilter('query', queries.data)
  const dateFormat = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'short',
    timeStyle: 'short',
  })

  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('queries.title')}</PageTitle>
        {can('queries.create') && (
          <Button component={Link} to="/consultas/nueva" leftSection={<IconPlus size={16} />}>
            {t('queries.new')}
          </Button>
        )}
      </Group>
      <Text c="dimmed" size="sm">
        {t('queries.intro')}
      </Text>
      {queries.isPending && <Loader size="sm" aria-label={t('explorer.loading')} />}
      {queries.data?.length === 0 && (
        <Text c="dimmed" ta="center">
          {t('queries.empty')}
        </Text>
      )}
      {queries.data && queries.data.length > 0 && (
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
              <Table.Th>{t('queries.name')}</Table.Th>
              <Table.Th>{t('queries.connection')}</Table.Th>
              <Table.Th>{t('queries.owner')}</Table.Th>
              <Table.Th>{t('queries.updated')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {favorites.shown.map((q) => (
              <Table.Tr key={q.id}>
                <Table.Td>
                  <FavoriteButton type="query" id={q.id} name={q.name} />
                </Table.Td>
                <Table.Td>
                  <Anchor component={Link} to={`/consultas/${q.id}`}>
                    {q.name}
                  </Anchor>
                  {q.description && (
                    <Text size="xs" c="dimmed" lineClamp={1}>
                      {q.description}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <Group gap="xs">
                    {q.connection.name}
                    <Badge size="xs" variant="light">
                      {q.connection.engine}
                    </Badge>
                  </Group>
                </Table.Td>
                <Table.Td>{q.owner?.display_name ?? q.owner?.username ?? '—'}</Table.Td>
                <Table.Td>{dateFormat.format(new Date(q.updated_at))}</Table.Td>
                <Table.Td>
                  {q.permissions.includes('edit') && (
                    <Menu position="bottom-end" withinPortal>
                      <Menu.Target>
                        <ActionIcon
                          variant="subtle"
                          aria-label={t('queries.actionsFor', { name: q.name })}
                        >
                          <IconDots size={16} />
                        </ActionIcon>
                      </Menu.Target>
                      <Menu.Dropdown>
                        <Menu.Item
                          leftSection={<IconShare size={16} />}
                          onClick={() => setSharing(q)}
                        >
                          {t('queries.share')}
                        </Menu.Item>
                        <Menu.Item
                          leftSection={<IconTrash size={16} />}
                          color="red"
                          onClick={() => setDeleting(q)}
                        >
                          {t('queries.delete')}
                        </Menu.Item>
                      </Menu.Dropdown>
                    </Menu>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}

      {sharing && (
        <ShareModal
          objectType="query"
          objectId={sharing.id}
          name={sharing.name}
          opened
          onClose={() => setSharing(null)}
        />
      )}
      <Modal
        opened={deleting !== null}
        onClose={() => setDeleting(null)}
        title={t('queries.deleteTitle')}
      >
        <Stack>
          <Text>{t('queries.deleteConfirm', { name: deleting?.name ?? '' })}</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setDeleting(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              color="red"
              loading={remove.isPending}
              onClick={() =>
                deleting &&
                remove.mutate(deleting.id, {
                  onSuccess: () => {
                    notifications.show({ color: 'green', message: t('queries.deleted') })
                    setDeleting(null)
                  },
                })
              }
            >
              {t('common.delete')}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  )
}
