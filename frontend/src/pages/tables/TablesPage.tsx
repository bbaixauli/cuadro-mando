import {
  ActionIcon,
  Anchor,
  Button,
  Group,
  Loader,
  Menu,
  Modal,
  Stack,
  Table,
  Text,
} from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import { IconDots, IconPlus, IconShare, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'
import { useCan } from '../../api/auth'
import { type TableSummary, useDeleteTable, useSaveTable, useTables } from '../../api/tables'
import { errorMessage } from '../../app/errorMessage'
import { ShareModal } from '../../components/ShareModal'
import { TableDefinitionForm } from './TableDefinitionForm'
import { PageTitle } from '../../components/PageTitle'
import { FavoriteButton, FavoritesSwitch, FavoriteTh } from '../../components/Favorites'
import { useFavoriteFilter } from '../../api/favorites'

export function TablesPage() {
  const { t, i18n } = useTranslation()
  const can = useCan()
  const navigate = useNavigate()
  const tables = useTables()
  const save = useSaveTable()
  const [creating, createModal] = useDisclosure()
  const [sharing, setSharing] = useState<TableSummary | null>(null)
  const [deleting, setDeleting] = useState<TableSummary | null>(null)
  const favorites = useFavoriteFilter('table', tables.data)
  const dateFormat = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'short',
    timeStyle: 'short',
  })
  const number = new Intl.NumberFormat(i18n.language)

  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('tables.title')}</PageTitle>
        {can('tables.manage') && (
          <Button
            leftSection={<IconPlus size={16} />}
            onClick={() => {
              save.reset()
              createModal.open()
            }}
          >
            {t('tables.new')}
          </Button>
        )}
      </Group>
      <Text c="dimmed" size="sm">
        {t('tables.intro')}
      </Text>
      {tables.isPending && <Loader size="sm" aria-label={t('explorer.loading')} />}
      {tables.data?.length === 0 && (
        <Text c="dimmed" ta="center">
          {t('tables.empty')}
        </Text>
      )}
      {tables.data && tables.data.length > 0 && (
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
              <Table.Th>{t('tables.name')}</Table.Th>
              <Table.Th>{t('tables.rows')}</Table.Th>
              <Table.Th>{t('tables.owner')}</Table.Th>
              <Table.Th>{t('tables.updated')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {favorites.shown.map((table) => (
              <Table.Tr key={table.id}>
                <Table.Td>
                  <FavoriteButton type="table" id={table.id} name={table.name} />
                </Table.Td>
                <Table.Td>
                  <Anchor component={Link} to={`/tablas/${table.id}`}>
                    {table.name}
                  </Anchor>
                  {table.description && (
                    <Text size="xs" c="dimmed" lineClamp={1}>
                      {table.description}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>{number.format(table.row_count)}</Table.Td>
                <Table.Td>{table.owner?.display_name ?? table.owner?.username ?? '—'}</Table.Td>
                <Table.Td>{dateFormat.format(new Date(table.updated_at))}</Table.Td>
                <Table.Td>
                  {table.permissions.includes('edit') && (
                    <Menu position="bottom-end" withinPortal>
                      <Menu.Target>
                        <ActionIcon
                          variant="subtle"
                          aria-label={t('tables.actionsFor', { name: table.name })}
                        >
                          <IconDots size={16} />
                        </ActionIcon>
                      </Menu.Target>
                      <Menu.Dropdown>
                        <Menu.Item
                          leftSection={<IconShare size={16} />}
                          onClick={() => setSharing(table)}
                        >
                          {t('tables.share')}
                        </Menu.Item>
                        <Menu.Item
                          leftSection={<IconTrash size={16} />}
                          color="red"
                          onClick={() => setDeleting(table)}
                        >
                          {t('tables.delete')}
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

      <Modal opened={creating} onClose={createModal.close} title={t('tables.new')} size="xl">
        <TableDefinitionForm
          submitLabel={t('tables.definition.create')}
          pending={save.isPending}
          error={save.error}
          onSubmit={(body) =>
            save.mutate(
              { body },
              {
                onSuccess: (created) => {
                  createModal.close()
                  notifications.show({ color: 'green', message: t('tables.created') })
                  void navigate(`/tablas/${created.id}`)
                },
              },
            )
          }
        />
      </Modal>
      {sharing && (
        <ShareModal
          objectType="table"
          objectId={sharing.id}
          name={sharing.name}
          opened
          onClose={() => setSharing(null)}
        />
      )}
      <DeleteTableModal table={deleting} onClose={() => setDeleting(null)} />
    </Stack>
  )
}

export function DeleteTableModal({
  table,
  onClose,
  onDeleted,
}: {
  table: Pick<TableSummary, 'id' | 'name'> | null
  onClose: () => void
  onDeleted?: () => void
}) {
  const { t } = useTranslation()
  const remove = useDeleteTable()
  return (
    <Modal opened={table !== null} onClose={onClose} title={t('tables.deleteTitle')}>
      <Stack>
        <Text>{t('tables.deleteConfirm', { name: table?.name ?? '' })}</Text>
        {remove.error && <Text c="red">{errorMessage(remove.error, t)}</Text>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button
            color="red"
            loading={remove.isPending}
            onClick={() =>
              table &&
              remove.mutate(table.id, {
                onSuccess: () => {
                  notifications.show({ color: 'green', message: t('tables.deleted') })
                  onClose()
                  onDeleted?.()
                },
              })
            }
          >
            {t('tables.delete')}
          </Button>
        </Group>
      </Stack>
    </Modal>
  )
}
