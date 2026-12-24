import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Grid,
  Group,
  Loader,
  Modal,
  Select,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconRestore } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  type QueryDetail,
  type QueryVersionDetail,
  useQueryVersion,
  useQueryVersions,
  useRestoreVersion,
} from '../../api/savedQueries'
import { errorMessage } from '../../app/errorMessage'
import { lineDiff, stableJson } from './lineDiff'

const FIELDS = ['name', 'description', 'connection', 'sql', 'parameters', 'columns'] as const
type Field = (typeof FIELDS)[number]

function fieldText(version: QueryVersionDetail, field: Field): string {
  switch (field) {
    case 'name':
      return version.name
    case 'description':
      return version.description ?? ''
    case 'connection':
      return version.connection.name
    case 'sql':
      return version.sql
    case 'parameters':
      return version.parameters.length ? stableJson(version.parameters) : ''
    case 'columns':
      return version.columns.length ? stableJson(version.columns) : ''
  }
}

/** Historial de versiones de la definición: comparar dos versiones y restaurar una anterior. */
export function VersionsPanel({
  query,
  canEdit,
  dirty,
  onRestored,
}: {
  query: QueryDetail
  canEdit: boolean
  /** Si el formulario tiene cambios sin guardar (se perderán al restaurar). */
  dirty: boolean
  onRestored: (restored: QueryDetail) => void
}) {
  const { t, i18n } = useTranslation()
  const versions = useQueryVersions(query.id)
  const [selected, setSelected] = useState<number | null>(null)
  const [base, setBase] = useState<number | null>(null)
  const [confirming, setConfirming] = useState(false)
  const restore = useRestoreVersion()

  const items = versions.data ?? []
  const current = selected ?? items[0]?.version ?? null
  // Por defecto se compara con la versión anterior a la elegida.
  const previous = items.find((v) => current !== null && v.version < current)?.version ?? null
  const against = base !== null && base !== current ? base : previous
  const after = useQueryVersion(query.id, current)
  const before = useQueryVersion(query.id, against)

  if (versions.isPending) return <Loader size="sm" aria-label={t('queries.versions.loading')} />
  if (versions.error) return <Alert color="red">{errorMessage(versions.error, t)}</Alert>

  const chosen = items.find((v) => v.version === current)
  const doRestore = () => {
    if (current === null) return
    restore.mutate(
      { id: query.id, version: current },
      {
        onSuccess: (restored) => {
          setConfirming(false)
          setSelected(null)
          setBase(null)
          onRestored(restored)
          notifications.show({
            color: 'green',
            message: t('queries.versions.restored', {
              version: current,
              current: restored.version,
            }),
          })
        },
      },
    )
  }

  return (
    <Grid>
      <Grid.Col span={{ base: 12, lg: 5 }}>
        <Card withBorder>
          <Title order={2} size="h3" mb="xs">
            {t('queries.versions.title')}
          </Title>
          <Text size="sm" c="dimmed" mb="sm">
            {t('queries.versions.intro')}
          </Text>
          <Table.ScrollContainer minWidth={420}>
            <Table highlightOnHover aria-label={t('queries.versions.title')}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t('queries.versions.version')}</Table.Th>
                  <Table.Th>{t('queries.versions.date')}</Table.Th>
                  <Table.Th>{t('queries.versions.author')}</Table.Th>
                  <Table.Th>{t('queries.versions.changes')}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {items.map((v) => (
                  <Table.Tr
                    key={v.version}
                    onClick={() => {
                      setSelected(v.version)
                      setBase(null)
                    }}
                    bg={v.version === current ? 'var(--mantine-primary-color-light)' : undefined}
                    style={{ cursor: 'pointer' }}
                    aria-selected={v.version === current}
                  >
                    <Table.Td>
                      <Group gap={4} wrap="nowrap">
                        <Text size="sm" fw={500}>
                          v{v.version}
                        </Text>
                        {v.current && (
                          <Badge size="xs" variant="light" style={{ flexShrink: 0 }}>
                            {t('queries.versions.current')}
                          </Badge>
                        )}
                      </Group>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{new Date(v.created_at).toLocaleString(i18n.language)}</Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{v.created_by ?? '—'}</Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">
                        {v.restored_from !== null
                          ? t('queries.versions.restoredFrom', { version: v.restored_from })
                          : v.changes.length
                            ? v.changes
                                .map((c) => t(`queries.versions.fields.${c as Field}`))
                                .join(', ')
                            : t('queries.versions.created')}
                      </Text>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
      </Grid.Col>
      <Grid.Col span={{ base: 12, lg: 7 }}>
        <Card withBorder>
          <Group justify="space-between" align="end" mb="sm">
            <Group align="end" gap="xs">
              <Title order={2} size="h3">
                {t('queries.versions.compareTitle', { version: current ?? '—' })}
              </Title>
              {items.length > 1 && (
                <Select
                  size="xs"
                  label={t('queries.versions.against')}
                  data={items
                    .filter((v) => v.version !== current)
                    .map((v) => ({ value: String(v.version), label: `v${v.version}` }))}
                  value={against === null ? null : String(against)}
                  onChange={(v) => setBase(v === null ? null : Number(v))}
                  allowDeselect={false}
                  w={110}
                />
              )}
            </Group>
            {canEdit && chosen && !chosen.current && (
              <Tooltip
                label={t('queries.versions.connectionMissing', {
                  name: after.data?.connection.name ?? '',
                })}
                disabled={after.data?.connection.exists !== false}
              >
                <Button
                  size="xs"
                  variant="light"
                  leftSection={<IconRestore size={14} />}
                  onClick={() => setConfirming(true)}
                  disabled={after.data?.connection.exists === false}
                >
                  {t('queries.versions.restore', { version: current ?? '' })}
                </Button>
              </Tooltip>
            )}
          </Group>
          {after.isPending || (against !== null && before.isPending) ? (
            <Loader size="sm" aria-label={t('queries.versions.loading')} />
          ) : after.data ? (
            <Comparison before={against === null ? undefined : before.data} after={after.data} />
          ) : null}
        </Card>
      </Grid.Col>

      <Modal
        opened={confirming}
        onClose={() => setConfirming(false)}
        title={t('queries.versions.restoreTitle', { version: current ?? '' })}
      >
        <Stack>
          <Text size="sm">
            {t('queries.versions.restoreConfirm', {
              version: current ?? '',
              next: query.version + 1,
            })}
          </Text>
          {dirty && <Alert color="yellow">{t('queries.versions.unsavedLost')}</Alert>}
          {restore.error && <Alert color="red">{errorMessage(restore.error, t)}</Alert>}
          <Group justify="end">
            <Button variant="default" onClick={() => setConfirming(false)}>
              {t('common.cancel')}
            </Button>
            <Button onClick={doRestore} loading={restore.isPending}>
              {t('queries.versions.restoreAction')}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Grid>
  )
}

/** Diferencias campo a campo; sin ``before``, la definición completa de la primera versión. */
function Comparison({
  before,
  after,
}: {
  before: QueryVersionDetail | undefined
  after: QueryVersionDetail
}) {
  const { t } = useTranslation()
  const changed = FIELDS.filter(
    (f) => before === undefined || fieldText(before, f) !== fieldText(after, f),
  )
  if (changed.length === 0) return <Text c="dimmed">{t('queries.versions.noDifferences')}</Text>
  return (
    <Stack gap="sm">
      {changed.map((field) => (
        <Stack key={field} gap={4}>
          <Text size="sm" fw={500}>
            {t(`queries.versions.fields.${field}`)}
          </Text>
          <DiffBlock
            before={before ? fieldText(before, field) : ''}
            after={fieldText(after, field)}
          />
        </Stack>
      ))}
    </Stack>
  )
}

const COLORS = {
  add: 'var(--mantine-color-green-light)',
  del: 'var(--mantine-color-red-light)',
  same: undefined,
}
const SIGNS = { add: '+', del: '−', same: ' ' }

function DiffBlock({ before, after }: { before: string; after: string }) {
  const { t } = useTranslation()
  const lines = lineDiff(before, after)
  if (lines.length === 0) {
    return (
      <Text size="sm" c="dimmed">
        {t('queries.versions.empty')}
      </Text>
    )
  }
  return (
    <Box
      component="pre"
      m={0}
      p="xs"
      fz="xs"
      ff="monospace"
      style={{
        overflowX: 'auto',
        maxHeight: 360,
        border: '1px solid var(--mantine-color-default-border)',
        borderRadius: 'var(--mantine-radius-sm)',
      }}
    >
      {lines.map((line, i) => (
        <Box
          key={i}
          component="div"
          bg={COLORS[line.kind]}
          data-diff={line.kind}
          aria-label={line.kind === 'same' ? undefined : t(`queries.versions.line.${line.kind}`)}
        >
          {SIGNS[line.kind]} {line.text}
        </Box>
      ))}
    </Box>
  )
}
