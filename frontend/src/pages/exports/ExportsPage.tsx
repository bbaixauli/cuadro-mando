import { ActionIcon, Alert, Anchor, Badge, Loader, Stack, Table, Text } from '@mantine/core'
import { IconTrash } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import { exportFileUrl, useDeleteExport, useExports } from '../../api/exports'
import { errorMessage } from '../../app/errorMessage'
import { PageTitle } from '../../components/PageTitle'

const COLORS = {
  queued: 'gray',
  running: 'blue',
  success: 'green',
  failed: 'red',
  cancelled: 'orange',
} as const

/** Exportaciones grandes del usuario (las prepara un worker y caducan). */
export function ExportsPage() {
  const { t, i18n } = useTranslation()
  const exports = useExports()
  const remove = useDeleteExport()
  const date = (value: string) => new Date(value).toLocaleString(i18n.language)
  const number = new Intl.NumberFormat(i18n.language)

  return (
    <Stack>
      <PageTitle>{t('downloads.title')}</PageTitle>
      <Text c="dimmed">{t('downloads.intro')}</Text>
      {exports.isPending ? (
        <Loader aria-label={t('schedule.loading')} />
      ) : exports.error ? (
        <Alert color="red">{errorMessage(exports.error, t)}</Alert>
      ) : exports.data.length === 0 ? (
        <Text c="dimmed">{t('downloads.empty')}</Text>
      ) : (
        <Table.ScrollContainer minWidth={700}>
          <Table striped aria-label={t('downloads.title')}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t('downloads.columns.file')}</Table.Th>
                <Table.Th>{t('downloads.columns.dataset')}</Table.Th>
                <Table.Th>{t('downloads.columns.status')}</Table.Th>
                <Table.Th>{t('downloads.columns.rows')}</Table.Th>
                <Table.Th>{t('downloads.columns.created')}</Table.Th>
                <Table.Th>{t('downloads.columns.expires')}</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {exports.data.map((e) => (
                <Table.Tr key={e.id}>
                  <Table.Td>
                    {e.status === 'success' ? (
                      <Anchor href={exportFileUrl(e.id)} download={e.file_name}>
                        {e.file_name}
                      </Anchor>
                    ) : (
                      e.file_name
                    )}
                  </Table.Td>
                  <Table.Td>{e.dataset_name}</Table.Td>
                  <Table.Td>
                    <Badge color={COLORS[e.status]} variant="light">
                      {t(`schedule.status.${e.status}`)}
                    </Badge>
                    {e.error && (
                      <Text size="xs" c="red">
                        {e.error}
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>{e.row_count === null ? '—' : number.format(e.row_count)}</Table.Td>
                  <Table.Td>{date(e.created_at)}</Table.Td>
                  <Table.Td>{date(e.expires_at)}</Table.Td>
                  <Table.Td>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label={t('downloads.remove', { name: e.file_name })}
                      onClick={() => remove.mutate(e.id)}
                    >
                      <IconTrash size={16} />
                    </ActionIcon>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Stack>
  )
}
