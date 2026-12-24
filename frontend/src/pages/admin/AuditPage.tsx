import {
  ActionIcon,
  Badge,
  Button,
  Code,
  Group,
  Menu,
  MultiSelect,
  Pagination,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
} from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import {
  IconChartBar,
  IconChevronDown,
  IconChevronRight,
  IconDownload,
  IconSearch,
} from '@tabler/icons-react'
import { Fragment, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import {
  type AuditAction,
  type AuditEvent,
  type AuditResult,
  useAuditCatalog,
  useAuditUsage,
  useAuditEvents,
  useExportAudit,
} from '../../api/audit'
import type { ExportFormat } from '../../api/exports'
import { errorMessage } from '../../app/errorMessage'
import { PageTitle } from '../../components/PageTitle'

const PAGE_SIZE = 50

const RESULT_COLORS: Record<AuditResult, string> = {
  success: 'green',
  failure: 'orange',
  denied: 'red',
}

/** Valor de un ``<input type="datetime-local">`` (hora local) a ISO 8601 con zona. */
function toIso(value: string): string | undefined {
  if (!value) return undefined
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString()
}

export function AuditPage() {
  const { t } = useTranslation()
  const catalog = useAuditCatalog()
  const usage = useAuditUsage()
  const [username, setUsername] = useState('')
  const [debouncedUsername] = useDebouncedValue(username, 300)
  const [actions, setActions] = useState<AuditAction[]>([])
  const [result, setResult] = useState<AuditResult | null>(null)
  const [since, setSince] = useState('')
  const [until, setUntil] = useState('')
  const [page, setPage] = useState(1)
  const [expanded, setExpanded] = useState<number | null>(null)
  const filters = {
    username: debouncedUsername.trim(),
    action: actions,
    result: result ?? undefined,
    since: toIso(since),
    until: toIso(until),
  }
  const events = useAuditEvents({ ...filters, offset: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE })
  const exporter = useExportAudit()
  const download = (format: ExportFormat) =>
    exporter.mutate(
      { filters, format },
      {
        onSuccess: ({ truncated }) =>
          truncated && notifications.show({ color: 'yellow', message: t('audit.truncated') }),
        onError: (error) => notifications.show({ color: 'red', message: errorMessage(error, t) }),
      },
    )
  const total = events.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const hasFilters = Boolean(username || actions.length || result || since || until)

  /** Cambia un filtro y vuelve a la primera página. */
  const filter =
    <T,>(setter: (value: T) => void) =>
    (value: T) => {
      setter(value)
      setPage(1)
    }

  const actionLabel = (action: string) =>
    t(`audit.actions.${action as AuditAction}`, { defaultValue: action })

  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('audit.title')}</PageTitle>
        <Group gap="sm">
          <Text c="dimmed" size="sm">
            {t('audit.total', { count: total })}
          </Text>
          {usage.data?.dashboard_id && (
            <Button
              variant="light"
              leftSection={<IconChartBar size={16} />}
              component={Link}
              to={`/cuadros/${usage.data.dashboard_id}`}
            >
              {t('audit.usage')}
            </Button>
          )}
          <Menu position="bottom-end">
            <Menu.Target>
              <Button
                variant="default"
                leftSection={<IconDownload size={16} />}
                loading={exporter.isPending}
                disabled={total === 0}
              >
                {t('audit.download')}
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              <Menu.Label>{t('audit.downloadHelp')}</Menu.Label>
              <Menu.Item onClick={() => download('csv')}>CSV</Menu.Item>
              <Menu.Item onClick={() => download('xlsx')}>Excel</Menu.Item>
              <Menu.Item onClick={() => download('json')}>JSON</Menu.Item>
            </Menu.Dropdown>
          </Menu>
        </Group>
      </Group>

      <Group align="end" gap="sm">
        <TextInput
          label={t('audit.userFilter')}
          leftSection={<IconSearch size={16} />}
          value={username}
          onChange={(e) => filter(setUsername)(e.currentTarget.value)}
          w={200}
        />
        <MultiSelect
          label={t('audit.actionFilter')}
          data={(catalog.data?.actions ?? []).map((a) => ({ value: a, label: actionLabel(a) }))}
          value={actions}
          onChange={(value) => filter(setActions)(value as AuditAction[])}
          clearable
          searchable
          w={320}
        />
        <Select
          label={t('audit.resultFilter')}
          placeholder={t('audit.anyResult')}
          data={(catalog.data?.results ?? []).map((r) => ({
            value: r,
            label: t(`audit.results.${r}`),
          }))}
          value={result}
          onChange={(value) => filter(setResult)(value as AuditResult | null)}
          clearable
          w={160}
        />
        <TextInput
          type="datetime-local"
          label={t('audit.since')}
          value={since}
          onChange={(e) => filter(setSince)(e.currentTarget.value)}
        />
        <TextInput
          type="datetime-local"
          label={t('audit.until')}
          value={until}
          onChange={(e) => filter(setUntil)(e.currentTarget.value)}
        />
        {hasFilters && (
          <Button
            variant="subtle"
            onClick={() => {
              setUsername('')
              setActions([])
              setResult(null)
              setSince('')
              setUntil('')
              setPage(1)
            }}
          >
            {t('audit.clear')}
          </Button>
        )}
      </Group>

      <Table.ScrollContainer minWidth={900}>
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={40} />
              <Table.Th>{t('audit.when')}</Table.Th>
              <Table.Th>{t('audit.user')}</Table.Th>
              <Table.Th>{t('audit.action')}</Table.Th>
              <Table.Th>{t('audit.object')}</Table.Th>
              <Table.Th>{t('audit.result')}</Table.Th>
              <Table.Th>{t('audit.client')}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {events.data?.items.map((event) => (
              <Fragment key={event.id}>
                <Table.Tr>
                  <Table.Td>
                    <ActionIcon
                      variant="subtle"
                      aria-label={t('audit.showDetail', { id: event.id })}
                      aria-expanded={expanded === event.id}
                      onClick={() => setExpanded(expanded === event.id ? null : event.id)}
                    >
                      {expanded === event.id ? (
                        <IconChevronDown size={16} />
                      ) : (
                        <IconChevronRight size={16} />
                      )}
                    </ActionIcon>
                  </Table.Td>
                  <Table.Td>{new Date(event.occurred_at).toLocaleString('es-ES')}</Table.Td>
                  <Table.Td>{event.username ?? '—'}</Table.Td>
                  <Table.Td>{actionLabel(event.action)}</Table.Td>
                  <Table.Td>
                    <ObjectCell event={event} />
                  </Table.Td>
                  <Table.Td>
                    <Badge color={RESULT_COLORS[event.result as AuditResult]} variant="light">
                      {t(`audit.results.${event.result as AuditResult}`, {
                        defaultValue: event.result,
                      })}
                    </Badge>
                  </Table.Td>
                  <Table.Td>{event.client_ip ?? '—'}</Table.Td>
                </Table.Tr>
                {expanded === event.id && (
                  <Table.Tr>
                    <Table.Td />
                    <Table.Td colSpan={6}>
                      <EventDetail event={event} />
                    </Table.Td>
                  </Table.Tr>
                )}
              </Fragment>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {events.data && events.data.items.length === 0 && (
        <Text c="dimmed" ta="center">
          {t('audit.empty')}
        </Text>
      )}
      {totalPages > 1 && (
        <Pagination value={page} onChange={setPage} total={totalPages} withEdges />
      )}
    </Stack>
  )
}

function ObjectCell({ event }: { event: AuditEvent }) {
  const { t } = useTranslation()
  if (!event.object_type) return <>—</>
  const type = t(`audit.objectTypes.${event.object_type as 'user' | 'role' | 'token'}`, {
    defaultValue: event.object_type,
  })
  return (
    <>
      <Text size="sm">{event.object_name ?? event.object_id}</Text>
      <Text size="xs" c="dimmed">
        {type}
      </Text>
    </>
  )
}

function EventDetail({ event }: { event: AuditEvent }) {
  const { t } = useTranslation()
  return (
    <Stack gap={4}>
      <Group gap="lg">
        {event.duration_ms !== null && (
          <Text size="sm">
            <b>{t('audit.duration')}:</b> {t('audit.durationMs', { ms: event.duration_ms })}
          </Text>
        )}
        {event.request_id && (
          <Text size="sm">
            <b>{t('audit.requestId')}:</b> <Code>{event.request_id}</Code>
          </Text>
        )}
      </Group>
      {event.user_agent && (
        <Text size="sm">
          <b>{t('audit.userAgent')}:</b> {event.user_agent}
        </Text>
      )}
      {event.detail && (
        <Code block aria-label={t('audit.detail')}>
          {JSON.stringify(event.detail, null, 2)}
        </Code>
      )}
    </Stack>
  )
}
