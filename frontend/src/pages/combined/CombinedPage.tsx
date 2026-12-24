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
import { notifications } from '@mantine/notifications'
import { IconDots, IconPlus, IconShare, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { useCan } from '../../api/auth'
import { type Dataset, useDeleteCombined, useDatasets } from '../../api/datasets'
import { errorMessage } from '../../app/errorMessage'
import { ShareModal } from '../../components/ShareModal'
import { PageTitle } from '../../components/PageTitle'
import { FavoriteButton, FavoritesSwitch, FavoriteTh } from '../../components/Favorites'
import { useFavoriteFilter } from '../../api/favorites'

/** Datasets combinados que el usuario puede ver. */
export function CombinedPage() {
  const { t, i18n } = useTranslation()
  const can = useCan()
  const datasets = useDatasets()
  const [sharing, setSharing] = useState<Dataset | null>(null)
  const [deleting, setDeleting] = useState<Dataset | null>(null)
  const combined = datasets.data?.filter((d) => d.kind === 'combined')
  const favorites = useFavoriteFilter('dataset', combined)
  const names = new Map((datasets.data ?? []).map((d) => [d.id, d.name]))
  const dateFormat = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'short',
    timeStyle: 'short',
  })

  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('combined.title')}</PageTitle>
        {can('queries.create') && (
          <Button component={Link} to="/combinados/nuevo" leftSection={<IconPlus size={16} />}>
            {t('combined.new')}
          </Button>
        )}
      </Group>
      <Text c="dimmed" size="sm">
        {t('combined.intro')}
      </Text>
      {datasets.isPending && <Loader size="sm" aria-label={t('explorer.loading')} />}
      {combined?.length === 0 && (
        <Text c="dimmed" ta="center">
          {t('combined.empty')}
        </Text>
      )}
      {combined && combined.length > 0 && (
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
              <Table.Th>{t('combined.name')}</Table.Th>
              <Table.Th>{t('combined.sources')}</Table.Th>
              <Table.Th>{t('combined.dataAt')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {favorites.shown.map((dataset) => (
              <Table.Tr key={dataset.id}>
                <Table.Td>
                  <FavoriteButton type="dataset" id={dataset.id} name={dataset.name} />
                </Table.Td>
                <Table.Td>
                  <Anchor component={Link} to={`/combinados/${dataset.id}`}>
                    {dataset.name}
                  </Anchor>
                  {dataset.description && (
                    <Text size="xs" c="dimmed" lineClamp={1}>
                      {dataset.description}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  {(dataset.definition?.sources ?? [])
                    .map((s) => names.get(s.dataset_id) ?? s.alias)
                    .join(' · ')}
                </Table.Td>
                <Table.Td>
                  {dataset.data_at ? dateFormat.format(new Date(dataset.data_at)) : '—'}
                </Table.Td>
                <Table.Td>
                  {dataset.permissions.includes('edit') && (
                    <Menu position="bottom-end" withinPortal>
                      <Menu.Target>
                        <ActionIcon
                          variant="subtle"
                          aria-label={t('combined.actionsFor', { name: dataset.name })}
                        >
                          <IconDots size={16} />
                        </ActionIcon>
                      </Menu.Target>
                      <Menu.Dropdown>
                        <Menu.Item
                          leftSection={<IconShare size={16} />}
                          onClick={() => setSharing(dataset)}
                        >
                          {t('combined.share')}
                        </Menu.Item>
                        <Menu.Item
                          leftSection={<IconTrash size={16} />}
                          color="red"
                          onClick={() => setDeleting(dataset)}
                        >
                          {t('combined.delete')}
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
          objectType="dataset"
          objectId={sharing.id}
          name={sharing.name}
          opened
          onClose={() => setSharing(null)}
        />
      )}
      <DeleteCombinedModal dataset={deleting} onClose={() => setDeleting(null)} />
    </Stack>
  )
}

export function DeleteCombinedModal({
  dataset,
  onClose,
  onDeleted,
}: {
  dataset: Pick<Dataset, 'id' | 'name'> | null
  onClose: () => void
  onDeleted?: () => void
}) {
  const { t } = useTranslation()
  const remove = useDeleteCombined()
  return (
    <Modal opened={dataset !== null} onClose={onClose} title={t('combined.deleteTitle')}>
      <Stack>
        <Text>{t('combined.deleteConfirm', { name: dataset?.name ?? '' })}</Text>
        {remove.error && <Text c="red">{errorMessage(remove.error, t)}</Text>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button
            color="red"
            loading={remove.isPending}
            onClick={() =>
              dataset &&
              remove.mutate(dataset.id, {
                onSuccess: () => {
                  notifications.show({ color: 'green', message: t('combined.deleted') })
                  onClose()
                  onDeleted?.()
                },
              })
            }
          >
            {t('combined.delete')}
          </Button>
        </Group>
      </Stack>
    </Modal>
  )
}
