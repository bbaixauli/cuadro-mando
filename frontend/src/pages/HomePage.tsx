import {
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core'
import {
  IconAlertTriangle,
  IconArrowsJoin,
  IconChartBar,
  IconCircleCheck,
  IconCircleX,
  IconFileDatabase,
  IconPlus,
  IconTable,
} from '@tabler/icons-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { useCan, useMe } from '../api/auth'
import type { FavoriteType } from '../api/favorites'
import {
  type Home,
  type ObjectRef,
  objectPath,
  type ScheduledQuery,
  type StatusCheck,
  useHome,
} from '../api/home'
import { FavoriteButton } from '../components/Favorites'
import { PageTitle } from '../components/PageTitle'

const TYPE_ICONS: Record<FavoriteType, typeof IconChartBar> = {
  dashboard: IconChartBar,
  query: IconFileDatabase,
  table: IconTable,
  dataset: IconArrowsJoin,
}

/** Resumen personal: bienvenida, destacados, favoritos, usados recientemente, planificadas y,
 * si procede, el estado. */
export function HomePage() {
  const { t } = useTranslation()
  const can = useCan()
  const me = useMe()
  const home = useHome()
  const user = me.data?.user
  const name = user?.display_name || user?.username

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-start">
        <div>
          <PageTitle>{t('home.title')}</PageTitle>
          {name && <Text c="dimmed">{t('home.greeting', { name })}</Text>}
        </div>
        <Group gap="xs">
          {can('queries.create') && (
            <Button
              variant="default"
              component={Link}
              to="/consultas/nueva"
              leftSection={<IconPlus size={16} />}
            >
              {t('home.newQuery')}
            </Button>
          )}
          {can('dashboards.create') && (
            <Button component={Link} to="/cuadros?nuevo" leftSection={<IconPlus size={16} />}>
              {t('home.newDashboard')}
            </Button>
          )}
        </Group>
      </Group>

      {home.isPending && <Loader size="sm" aria-label={t('common.loading')} />}
      {home.data && <HomeSections home={home.data} canSeeSystem={can('connections.manage')} />}
    </Stack>
  )
}

function HomeSections({ home, canSeeSystem }: { home: Home; canSeeSystem: boolean }) {
  const { t } = useTranslation()
  return (
    <>
      {home.welcome && <WelcomeCard welcome={home.welcome} />}

      {home.featured.length > 0 && (
        <Section title={t('home.featuredTitle')}>
          <ObjectCards items={home.featured} />
        </Section>
      )}

      <Section title={t('home.favorites.title')}>
        {home.favorites.length === 0 ? (
          <Text c="dimmed" size="sm">
            {t('home.favorites.empty')}
          </Text>
        ) : (
          <ObjectCards items={home.favorites} />
        )}
      </Section>

      {home.recent.length > 0 && (
        <Section title={t('home.recent.title')}>
          <RecentTable home={home} />
        </Section>
      )}
      {home.recent.length === 0 && home.suggested.length > 0 && (
        <Section title={t('home.suggested.title')}>
          <Text c="dimmed" size="sm">
            {t('home.suggested.intro')}
          </Text>
          <ObjectCards items={home.suggested} />
        </Section>
      )}

      {home.scheduled && <ScheduledSection scheduled={home.scheduled} />}

      {home.status && <StatusLine checks={home.status} canSeeSystem={canSeeSystem} />}
    </>
  )
}

/** Texto de la organización (sin HTML: un párrafo por línea) y sus enlaces. */
function WelcomeCard({ welcome }: { welcome: NonNullable<Home['welcome']> }) {
  const { t } = useTranslation()
  const paragraphs = (welcome.text ?? '').split(/\n+/).filter((p) => p.trim())
  return (
    <Card withBorder padding="md" component="section" aria-label={t('home.welcomeLabel')}>
      <Stack gap="xs">
        {paragraphs.map((paragraph, index) => (
          <Text key={index}>{paragraph}</Text>
        ))}
        {welcome.links.length > 0 && (
          <Group gap="md">
            {welcome.links.map((link) => (
              <Anchor
                key={link.url}
                href={link.url}
                {...(link.url.startsWith('http')
                  ? { target: '_blank', rel: 'noopener noreferrer' }
                  : {})}
              >
                {link.label}
              </Anchor>
            ))}
          </Group>
        )}
      </Stack>
    </Card>
  )
}

function Section({
  title,
  aside,
  children,
}: {
  title: string
  aside?: ReactNode
  children: ReactNode
}) {
  return (
    <Stack gap="xs" component="section" aria-label={title}>
      <Group justify="space-between">
        <Title order={2} size="h4">
          {title}
        </Title>
        {aside}
      </Group>
      {children}
    </Stack>
  )
}

function ObjectCards({ items }: { items: ObjectRef[] }) {
  const { t } = useTranslation()
  return (
    <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
      {items.map((item) => {
        const Icon = TYPE_ICONS[item.object_type]
        return (
          <Card key={`${item.object_type}-${item.object_id}`} withBorder padding="sm">
            <Group justify="space-between" wrap="nowrap" align="flex-start">
              <Group gap="xs" wrap="nowrap" align="flex-start">
                <Icon size={20} aria-hidden style={{ flexShrink: 0, marginTop: 2 }} />
                <div>
                  <Anchor component={Link} to={objectPath(item)} fw={500}>
                    {item.name}
                  </Anchor>
                  <Text size="xs" c="dimmed">
                    {t(`home.types.${item.object_type}`)}
                  </Text>
                  {item.description && (
                    <Text size="sm" c="dimmed" lineClamp={2}>
                      {item.description}
                    </Text>
                  )}
                </div>
              </Group>
              <FavoriteButton type={item.object_type} id={item.object_id} name={item.name} />
            </Group>
          </Card>
        )
      })}
    </SimpleGrid>
  )
}

function useDateFormat() {
  const { i18n } = useTranslation()
  return new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'short' })
}

function RecentTable({ home }: { home: Home }) {
  const { t } = useTranslation()
  const date = useDateFormat()
  return (
    <Table striped>
      <Table.Caption>{t('home.recent.caption')}</Table.Caption>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>{t('home.recent.name')}</Table.Th>
          <Table.Th>{t('home.recent.type')}</Table.Th>
          <Table.Th>{t('home.recent.usedAt')}</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {home.recent.map((item) => (
          <Table.Tr key={`${item.object_type}-${item.object_id}`}>
            <Table.Td>
              <Anchor component={Link} to={objectPath(item)}>
                {item.name}
              </Anchor>
            </Table.Td>
            <Table.Td>{t(`home.types.${item.object_type}`)}</Table.Td>
            <Table.Td>{date.format(new Date(item.used_at))}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  )
}

function ScheduledSection({ scheduled }: { scheduled: NonNullable<Home['scheduled']> }) {
  const { t, i18n } = useTranslation()
  const date = useDateFormat()
  const number = new Intl.NumberFormat(i18n.language)
  const aside =
    scheduled.failed_recently > 0 ? (
      <Badge color="red" variant="light" leftSection={<IconAlertTriangle size={14} />}>
        {t('home.scheduled.failedRecently', { count: scheduled.failed_recently })}
      </Badge>
    ) : (
      <Badge color="green" variant="light" leftSection={<IconCircleCheck size={14} />}>
        {t('home.scheduled.allOk')}
      </Badge>
    )

  const lastRun = (q: ScheduledQuery) => {
    if (!q.last_run) return <Text c="dimmed">{t('home.scheduled.never')}</Text>
    const run = q.last_run
    const failed = run.status === 'failed'
    return (
      <Stack gap={2}>
        <Group gap="xs">
          <Badge
            color={failed ? 'red' : run.status === 'success' ? 'green' : 'gray'}
            variant="light"
          >
            {t(`home.scheduled.status.${run.status}`, { defaultValue: run.status })}
          </Badge>
          <Text size="sm">{date.format(new Date(run.at))}</Text>
        </Group>
        {failed && run.error && (
          <Text size="xs" c="red" lineClamp={2}>
            {run.error}
          </Text>
        )}
        {!failed && run.row_count != null && (
          <Text size="xs" c="dimmed">
            {t('home.scheduled.rows', { count: run.row_count, n: number.format(run.row_count) })}
          </Text>
        )}
      </Stack>
    )
  }

  const deliveries = (q: ScheduledQuery) => {
    const d = q.deliveries
    if (!d) return <Text c="dimmed">—</Text>
    return (
      <Group gap={4}>
        {d.success > 0 && (
          <Badge color="green" variant="light">
            {t('home.scheduled.delivered', { count: d.success })}
          </Badge>
        )}
        {d.failed > 0 && (
          <Badge color="red" variant="light">
            {t('home.scheduled.deliveryFailed', { count: d.failed })}
          </Badge>
        )}
        {d.pending > 0 && (
          <Badge color="gray" variant="light">
            {t('home.scheduled.pending', { count: d.pending })}
          </Badge>
        )}
        {d.skipped > 0 && (
          <Badge color="gray" variant="outline">
            {t('home.scheduled.skipped', { count: d.skipped })}
          </Badge>
        )}
      </Group>
    )
  }

  return (
    <Section title={t('home.scheduled.title')} aside={aside}>
      <Table striped>
        <Table.Caption>
          {scheduled.total > scheduled.items.length
            ? t('home.scheduled.captionSome', {
                shown: scheduled.items.length,
                total: scheduled.total,
              })
            : t('home.scheduled.caption')}
        </Table.Caption>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>{t('home.scheduled.query')}</Table.Th>
            <Table.Th>{t('home.scheduled.lastRun')}</Table.Th>
            <Table.Th>{t('home.scheduled.nextRun')}</Table.Th>
            <Table.Th>{t('home.scheduled.deliveries')}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {scheduled.items.map((q) => (
            <Table.Tr key={q.query_id}>
              <Table.Td>
                <Anchor component={Link} to={`/consultas/${q.query_id}?pestana=planificacion`}>
                  {q.name}
                </Anchor>
              </Table.Td>
              <Table.Td>{lastRun(q)}</Table.Td>
              <Table.Td>
                {q.next_run_at ? (
                  date.format(new Date(q.next_run_at))
                ) : (
                  <Text c="dimmed" size="sm">
                    {t('home.scheduled.paused')}
                  </Text>
                )}
              </Table.Td>
              <Table.Td>{deliveries(q)}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Section>
  )
}

const STATUS_ICONS = {
  ok: IconCircleCheck,
  warning: IconAlertTriangle,
  error: IconCircleX,
} as const
const STATUS_COLORS = { ok: 'green', warning: 'yellow', error: 'red' } as const

function StatusLine({ checks, canSeeSystem }: { checks: StatusCheck[]; canSeeSystem: boolean }) {
  const { t } = useTranslation()
  return (
    <Section title={t('home.system.title')}>
      <Card withBorder padding="sm">
        <Group justify="space-between">
          <Group gap="md">
            {checks.map((check) => {
              const Icon = STATUS_ICONS[check.status]
              const value =
                check.key === 'workers' && check.status === 'ok' && check.detail
                  ? t('home.system.workers', { count: Number(check.detail) })
                  : t(`home.system.states.${check.status}`)
              return (
                <Group key={check.key} gap={6} wrap="nowrap">
                  <Icon
                    size={18}
                    color={`var(--mantine-color-${STATUS_COLORS[check.status]}-8)`}
                    aria-hidden
                  />
                  <Text size="sm">
                    {t(`home.system.checks.${check.key}`)}:{' '}
                    <Text span size="sm" fw={500}>
                      {value}
                    </Text>
                  </Text>
                </Group>
              )
            })}
          </Group>
          {canSeeSystem && (
            <Anchor component={Link} to="/admin/estado" size="sm">
              {t('home.system.link')}
            </Anchor>
          )}
        </Group>
      </Card>
    </Section>
  )
}
