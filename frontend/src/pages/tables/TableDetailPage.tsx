import { Alert, Button, Group, Loader, Stack, Tabs, Text } from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconShare, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router'
import { type TableDetail, useSaveTable, useTable } from '../../api/tables'
import { errorMessage } from '../../app/errorMessage'
import { AnalyzeDatasetButton } from '../../components/AnalysisModal'
import { DownloadMenu } from '../../components/DownloadMenu'
import { ShareModal } from '../../components/ShareModal'
import { NotFoundPage } from '../NotFoundPage'
import { DatasetPanel } from '../queries/DataPanel'
import { DatasetSecurityPanel } from '../queries/SecurityPanel'
import { RowsGrid } from './RowsGrid'
import { TableDefinitionForm } from './TableDefinitionForm'
import { DeleteTableModal } from './TablesPage'
import { PageTitle } from '../../components/PageTitle'
import { FavoriteButton } from '../../components/Favorites'

export function TableDetailPage() {
  const { t } = useTranslation()
  const id = Number(useParams().id)
  const table = useTable(id)
  if (table.isPending) return <Loader size="sm" aria-label={t('explorer.loading')} />
  if (table.error) {
    if ('status' in table.error && table.error.status === 404) return <NotFoundPage />
    return <Alert color="red">{errorMessage(table.error, t)}</Alert>
  }
  return <TableView table={table.data} />
}

function TableView({ table }: { table: TableDetail }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const save = useSaveTable()
  const [sharing, setSharing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const canEdit = table.permissions.includes('edit')
  const canDownload = table.permissions.includes('download')

  return (
    <Stack>
      <Group justify="space-between" align="flex-start">
        <div>
          <Group gap="xs">
            <PageTitle>{table.name}</PageTitle>
            <FavoriteButton type="table" id={table.id} name={table.name} />
          </Group>
          {table.description && (
            <Text size="sm" c="dimmed">
              {table.description}
            </Text>
          )}
        </div>
        <Group gap="xs">
          {/* Quien edita ve la rejilla de filas, no el panel de datos con su botón. */}
          {canEdit && table.dataset_id !== null && (
            <AnalyzeDatasetButton datasetId={table.dataset_id} />
          )}
          {canDownload && table.dataset_id !== null && (
            <DownloadMenu datasetId={table.dataset_id} />
          )}
          {canEdit && (
            <>
              <Button
                variant="default"
                leftSection={<IconShare size={16} />}
                onClick={() => setSharing(true)}
              >
                {t('tables.share')}
              </Button>
              <Button
                variant="subtle"
                color="red"
                leftSection={<IconTrash size={16} />}
                onClick={() => setDeleting(true)}
              >
                {t('tables.delete')}
              </Button>
            </>
          )}
        </Group>
      </Group>

      <Tabs defaultValue="data" keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="data">{t('tables.tabs.data')}</Tabs.Tab>
          {canEdit && <Tabs.Tab value="definition">{t('tables.tabs.definition')}</Tabs.Tab>}
          {canEdit && table.dataset_id !== null && (
            <Tabs.Tab value="security">{t('tables.tabs.security')}</Tabs.Tab>
          )}
        </Tabs.List>
        <Tabs.Panel value="data" pt="sm">
          {canEdit ? (
            <RowsGrid table={table} />
          ) : (
            <Stack>
              <Text size="sm" c="dimmed">
                {t('tables.grid.readOnly')}
              </Text>
              <DatasetPanel datasetId={table.dataset_id} canDownload={false} />
            </Stack>
          )}
        </Tabs.Panel>
        {canEdit && (
          <Tabs.Panel value="definition" pt="sm">
            <TableDefinitionForm
              key={table.updated_at}
              initial={table}
              submitLabel={t('tables.definition.save')}
              pending={save.isPending}
              error={save.error}
              onSubmit={(body) =>
                save.mutate(
                  { id: table.id, body },
                  {
                    onSuccess: () =>
                      notifications.show({ color: 'green', message: t('tables.saved') }),
                  },
                )
              }
            />
          </Tabs.Panel>
        )}
        {canEdit && table.dataset_id !== null && (
          <Tabs.Panel value="security" pt="sm">
            <DatasetSecurityPanel
              datasetId={table.dataset_id}
              objectType="table"
              objectId={table.id}
            />
          </Tabs.Panel>
        )}
      </Tabs>

      <ShareModal
        objectType="table"
        objectId={table.id}
        name={table.name}
        opened={sharing}
        onClose={() => setSharing(false)}
      />
      <DeleteTableModal
        table={deleting ? table : null}
        onClose={() => setDeleting(false)}
        onDeleted={() => void navigate('/tablas')}
      />
    </Stack>
  )
}
