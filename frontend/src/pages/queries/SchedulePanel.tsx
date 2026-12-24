import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  NumberInput,
  Select,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconDeviceFloppy, IconPlayerStop, IconTrash } from '@tabler/icons-react'
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMe } from '../../api/auth'
import { type QueryDetail, type RetentionIn, useSaveQuery } from '../../api/savedQueries'
import {
  isActive,
  type RetentionReason,
  runsKey,
  type Schedule,
  type Snapshot,
  type SnapshotStatus,
  useCancelRun,
  useDeleteSchedule,
  useRuns,
  useSaveSchedule,
  useSchedule,
} from '../../api/schedules'
import { errorMessage } from '../../app/errorMessage'
import { ValueInput } from './QueryParts'
import { DeliveriesPanel } from './DeliveriesPanel'
import { canRunQuery, fromJson, toJson, type Values } from './queryValues'
import { RunQueryButton } from './RunQuery'

const CRON_PRESETS = [
  { cron: '0 * * * *', key: 'hourly' },
  { cron: '0 6 * * *', key: 'daily' },
  { cron: '0 6 * * 1-5', key: 'weekdays' },
  { cron: '0 6 * * 1', key: 'weekly' },
  { cron: '0 6 1 * *', key: 'monthly' },
] as const

const STATUS_COLORS: Record<SnapshotStatus, string> = {
  queued: 'gray',
  running: 'blue',
  success: 'green',
  failed: 'red',
  cancelled: 'orange',
}

function timezones(): string[] {
  try {
    return Intl.supportedValuesOf('timeZone')
  } catch {
    return ['Europe/Madrid', 'UTC']
  }
}

interface Props {
  query: QueryDetail
}

/**
 * Planificación, ejecución bajo demanda, «Ejecutar ahora» e historial de ejecuciones de una
 * consulta guardada.
 */
export function SchedulePanel({ query }: Props) {
  const { t } = useTranslation()
  const schedule = useSchedule(query.id)
  const canEdit = query.permissions.includes('edit')
  return (
    <Stack>
      {canEdit && <OnDemandForm key={query.updated_at} query={query} />}
      <Card withBorder>
        <Title order={2} size="h3" mb="sm">
          {t('schedule.title')}
        </Title>
        {schedule.isPending ? (
          <Loader size="sm" aria-label={t('schedule.loading')} />
        ) : schedule.error ? (
          <Alert color="red">{errorMessage(schedule.error, t)}</Alert>
        ) : (
          <ScheduleForm
            key={schedule.data?.updated_at ?? 'none'}
            query={query}
            canEdit={canEdit}
            initial={schedule.data}
          />
        )}
      </Card>
      {canEdit && <DeliveriesPanel query={query} />}
      <RetentionForm key={`retention-${query.updated_at}`} query={query} canEdit={canEdit} />
      <RunHistory query={query} canEdit={canEdit} />
    </Stack>
  )
}

function OnDemandForm({ query }: Props) {
  const { t } = useTranslation()
  const save = useSaveQuery()
  const [enabled, setEnabled] = useState(query.on_demand)
  const [interval, setInterval] = useState<number | string>(query.on_demand_interval)
  const seconds = typeof interval === 'number' ? interval : Number(interval) || 0
  const changed = enabled !== query.on_demand || seconds !== query.on_demand_interval
  return (
    <Card withBorder>
      <Title order={2} size="h3" mb="xs">
        {t('schedule.onDemand.title')}
      </Title>
      <Text size="sm" c="dimmed" mb="sm">
        {t('schedule.onDemand.help')}
      </Text>
      <Group align="end">
        <Switch
          label={t('schedule.onDemand.enabled')}
          checked={enabled}
          onChange={(e) => setEnabled(e.currentTarget.checked)}
          mb={8}
        />
        <NumberInput
          label={t('schedule.onDemand.interval')}
          description={t('schedule.onDemand.intervalHelp')}
          value={interval}
          onChange={setInterval}
          min={0}
          max={86400}
          disabled={!enabled}
          w={260}
        />
        <Button
          variant="light"
          leftSection={<IconDeviceFloppy size={16} />}
          onClick={() =>
            save.mutate(
              { id: query.id, body: { on_demand: enabled, on_demand_interval: seconds } },
              {
                onSuccess: () =>
                  notifications.show({ color: 'green', message: t('schedule.onDemand.saved') }),
              },
            )
          }
          loading={save.isPending}
          disabled={!changed}
        >
          {t('schedule.onDemand.save')}
        </Button>
      </Group>
      {save.error && (
        <Alert color="red" mt="sm">
          {errorMessage(save.error, t)}
        </Alert>
      )}
    </Card>
  )
}

const RETENTION_FIELDS = ['last', 'daily', 'weekly', 'monthly'] as const

/** Retención de los resultados: la general o una propia (Abuelo-Padre-Hijo). */
function RetentionForm({ query, canEdit }: Props & { canEdit: boolean }) {
  const { t } = useTranslation()
  const save = useSaveQuery()
  const queryClient = useQueryClient()
  const { retention } = query
  const [useDefault, setUseDefault] = useState(!retention.custom)
  const [values, setValues] = useState<RetentionIn>(retention.policy)
  const shown = useDefault ? retention.default : values
  const changed =
    useDefault !== !retention.custom ||
    (!useDefault && RETENTION_FIELDS.some((f) => values[f] !== retention.policy[f]))
  const apply = () =>
    save.mutate(
      { id: query.id, body: { retention: useDefault ? null : values } },
      {
        onSuccess: () => {
          void queryClient.invalidateQueries({ queryKey: runsKey(query.id) })
          notifications.show({ color: 'green', message: t('schedule.retention.saved') })
        },
      },
    )
  return (
    <Card withBorder>
      <Title order={2} size="h3" mb="xs">
        {t('schedule.retention.title')}
      </Title>
      <Text size="sm" c="dimmed" mb="sm">
        {t('schedule.retention.help')}
      </Text>
      <Stack gap="sm">
        <Switch
          label={t('schedule.retention.useDefault')}
          checked={useDefault}
          onChange={(e) => setUseDefault(e.currentTarget.checked)}
          disabled={!canEdit}
        />
        <Group align="end">
          {RETENTION_FIELDS.map((field) => (
            <NumberInput
              key={field}
              label={t(`schedule.retention.fields.${field}`)}
              value={shown[field] ?? 0}
              onChange={(v) =>
                setValues((current) => ({ ...current, [field]: typeof v === 'number' ? v : 0 }))
              }
              min={field === 'last' ? 1 : 0}
              max={field === 'last' ? 1000 : 3660}
              disabled={useDefault || !canEdit}
              w={150}
            />
          ))}
          {canEdit && (
            <Button
              variant="light"
              leftSection={<IconDeviceFloppy size={16} />}
              onClick={apply}
              loading={save.isPending}
              disabled={!changed}
            >
              {t('schedule.retention.save')}
            </Button>
          )}
        </Group>
        {canEdit && changed && (
          <Text size="xs" c="dimmed">
            {t('schedule.retention.applyNow')}
          </Text>
        )}
      </Stack>
      {save.error && (
        <Alert color="red" mt="sm">
          {errorMessage(save.error, t)}
        </Alert>
      )}
    </Card>
  )
}

function RetentionBadges({ reasons }: { reasons: RetentionReason[] }) {
  const { t } = useTranslation()
  if (reasons.length === 0) return <>—</>
  return (
    <Group gap={4}>
      {reasons.map((r) => (
        <Badge key={r} size="xs" variant="outline" color="gray">
          {t(`schedule.retention.reasons.${r}`)}
        </Badge>
      ))}
    </Group>
  )
}

interface FormProps extends Props {
  canEdit: boolean
  initial: Schedule | null
}

function ScheduleForm({ query, canEdit, initial }: FormProps) {
  const queryId = query.id
  const parameters = query.parameters
  const { t, i18n } = useTranslation()
  const save = useSaveSchedule(queryId)
  const remove = useDeleteSchedule(queryId)
  const [cron, setCron] = useState(initial?.cron ?? '0 6 * * *')
  const [timezone, setTimezone] = useState<string | null>(initial?.timezone ?? null)
  const [enabled, setEnabled] = useState(initial?.enabled ?? true)
  const [retries, setRetries] = useState<number | null>(initial?.max_retries ?? null)
  const [values, setValues] = useState<Values>(() =>
    Object.fromEntries(Object.entries(initial?.values ?? {}).map(([k, v]) => [k, fromJson(v)])),
  )
  const readOnly = !canEdit
  const preset = CRON_PRESETS.find((p) => p.cron === cron)?.cron ?? null

  const submit = () => {
    const json = Object.fromEntries(
      parameters
        .filter((p) => values[p.name] !== undefined && values[p.name] !== '')
        .map((p) => [p.name, toJson(p.type, values[p.name]!)]),
    )
    save.mutate(
      { cron, timezone, enabled, max_retries: retries, values: json },
      {
        onSuccess: () => notifications.show({ color: 'green', message: t('schedule.saved') }),
      },
    )
  }

  return (
    <Stack>
      <Group align="end">
        <Select
          label={t('schedule.preset')}
          data={CRON_PRESETS.map((p) => ({ value: p.cron, label: t(`schedule.presets.${p.key}`) }))}
          value={preset}
          onChange={(v) => v && setCron(v)}
          placeholder={t('schedule.custom')}
          readOnly={readOnly}
          w={220}
        />
        <TextInput
          label={t('schedule.cron')}
          description={t('schedule.cronHelp')}
          value={cron}
          onChange={(e) => setCron(e.currentTarget.value)}
          readOnly={readOnly}
          required
          w={220}
          ff="monospace"
        />
        <Select
          label={t('schedule.timezone')}
          data={timezones()}
          value={timezone}
          onChange={setTimezone}
          placeholder={t('schedule.defaultTimezone')}
          searchable
          clearable
          readOnly={readOnly}
          w={220}
        />
        <NumberInput
          label={t('schedule.retries')}
          value={retries ?? ''}
          onChange={(v) => setRetries(typeof v === 'number' ? v : null)}
          placeholder={t('schedule.defaultRetries')}
          min={0}
          max={20}
          readOnly={readOnly}
          w={140}
        />
      </Group>
      {parameters.some((p) => p.name) && (
        <Group align="end">
          {parameters
            .filter((p) => p.name)
            .map((p) => (
              <ValueInput
                key={p.name}
                label={p.label || p.name}
                type={p.type ?? 'string'}
                choices={p.choices?.map((c) => fromJson(c.value))}
                value={values[p.name] ?? fromJson(p.default)}
                onChange={(v) => setValues({ ...values, [p.name]: v })}
                readOnly={readOnly}
                required={(p.required ?? true) && p.default == null}
              />
            ))}
        </Group>
      )}
      <Switch
        label={t('schedule.enabled')}
        checked={enabled}
        onChange={(e) => setEnabled(e.currentTarget.checked)}
        disabled={readOnly}
      />
      {initial && (
        <Text size="sm" c="dimmed">
          {initial.next_run_at
            ? t('schedule.nextRun', {
                date: new Date(initial.next_run_at).toLocaleString(i18n.language),
              })
            : t('schedule.paused')}
        </Text>
      )}
      {!initial && (
        <Text size="sm" c="dimmed">
          {t('schedule.none')}
        </Text>
      )}
      {save.error && <Alert color="red">{errorMessage(save.error, t)}</Alert>}
      {canEdit && (
        <Group>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            onClick={submit}
            loading={save.isPending}
            disabled={!cron.trim()}
          >
            {t('schedule.save')}
          </Button>
          {initial && (
            <Button
              variant="subtle"
              color="red"
              leftSection={<IconTrash size={16} />}
              onClick={() => remove.mutate()}
              loading={remove.isPending}
            >
              {t('schedule.remove')}
            </Button>
          )}
        </Group>
      )}
    </Stack>
  )
}

interface HistoryProps extends Props {
  canEdit: boolean
}

/** Valores de una ejecución, en una línea: «desde=2024-01-01, hasta=20». */
function formatValues(values: Snapshot['parameters']): string {
  const entries = Object.entries(values ?? {})
  return entries.length ? entries.map(([k, v]) => `${k}=${fromJson(v) || '∅'}`).join(', ') : '—'
}

function RunHistory({ query, canEdit }: HistoryProps) {
  const queryId = query.id
  const { t, i18n } = useTranslation()
  const me = useMe()
  const runs = useRuns(queryId)
  const cancel = useCancelRun(queryId)
  const canCancel = (s: Snapshot) =>
    isActive(s.status) && (canEdit || s.triggered_by === me.data?.user.username)
  const number = new Intl.NumberFormat(i18n.language)

  return (
    <Card withBorder>
      <Group justify="space-between" mb="sm">
        <Title order={2} size="h3">
          {t('schedule.history')}
        </Title>
        {canRunQuery(query) && <RunQueryButton query={query} label={t('schedule.runNow')} />}
      </Group>
      {cancel.error && (
        <Alert color="red" mb="sm">
          {errorMessage(cancel.error, t)}
        </Alert>
      )}
      {runs.isPending ? (
        <Loader size="sm" aria-label={t('schedule.loading')} />
      ) : runs.error ? (
        <Alert color="red">{errorMessage(runs.error, t)}</Alert>
      ) : runs.data.length === 0 ? (
        <Text size="sm" c="dimmed">
          {t('schedule.noRuns')}
        </Text>
      ) : (
        <Table.ScrollContainer minWidth={700}>
          <Table striped aria-label={t('schedule.history')}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t('schedule.columns.started')}</Table.Th>
                <Table.Th>{t('schedule.columns.status')}</Table.Th>
                <Table.Th>{t('schedule.columns.trigger')}</Table.Th>
                <Table.Th>{t('schedule.columns.attempt')}</Table.Th>
                <Table.Th>{t('schedule.columns.duration')}</Table.Th>
                <Table.Th>{t('schedule.columns.rows')}</Table.Th>
                {query.parameters.length > 0 && <Table.Th>{t('schedule.columns.values')}</Table.Th>}
                <Table.Th>{t('schedule.columns.version')}</Table.Th>
                <Table.Th>{t('schedule.columns.retention')}</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {runs.data.map((s) => (
                <Table.Tr key={s.id}>
                  <Table.Td>{new Date(s.started_at).toLocaleString(i18n.language)}</Table.Td>
                  <Table.Td>
                    <Tooltip label={s.error} disabled={!s.error} multiline maw={500}>
                      <Badge color={STATUS_COLORS[s.status]} variant="light">
                        {t(`schedule.status.${s.status}`)}
                      </Badge>
                    </Tooltip>
                    {s.error && (
                      <Text size="xs" c="red" lineClamp={2}>
                        {s.error}
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>
                    {t(`schedule.trigger.${s.trigger}`, { defaultValue: s.trigger })}
                    {s.triggered_by && s.trigger !== 'schedule' ? ` (${s.triggered_by})` : ''}
                  </Table.Td>
                  <Table.Td>{s.attempt}</Table.Td>
                  <Table.Td>
                    {s.duration_ms === null
                      ? '—'
                      : t('schedule.seconds', { value: number.format(s.duration_ms / 1000) })}
                  </Table.Td>
                  <Table.Td>
                    {s.row_count !== null
                      ? number.format(s.row_count)
                      : s.progress_rows != null
                        ? t('schedule.progress', { rows: number.format(s.progress_rows) })
                        : '—'}
                    {s.truncated ? ` ${t('schedule.truncated')}` : ''}
                  </Table.Td>
                  {query.parameters.length > 0 && (
                    <Table.Td>
                      <Text size="sm" ff="monospace">
                        {formatValues(s.parameters)}
                      </Text>
                    </Table.Td>
                  )}
                  <Table.Td>{s.query_version === null ? '—' : `v${s.query_version}`}</Table.Td>
                  <Table.Td>
                    <RetentionBadges reasons={s.retention ?? []} />
                  </Table.Td>
                  <Table.Td>
                    {canCancel(s) && (
                      <Button
                        size="compact-xs"
                        variant="subtle"
                        color="red"
                        leftSection={<IconPlayerStop size={14} />}
                        onClick={() => cancel.mutate(s.id)}
                        loading={cancel.isPending && cancel.variables === s.id}
                      >
                        {t('schedule.cancel')}
                      </Button>
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Card>
  )
}
