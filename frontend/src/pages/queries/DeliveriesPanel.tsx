import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Group,
  List,
  Loader,
  Menu,
  Modal,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Table,
  TagsInput,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
  VisuallyHidden,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import {
  IconChevronDown,
  IconCloudUpload,
  IconWorldUpload,
  IconFolder,
  IconLinkOff,
  IconMail,
  IconPencil,
  IconSend,
  IconTrash,
} from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  type Deliveries,
  type Delivery,
  type DeliveryRun,
  type DeliveryStatus,
  useDeleteDelivery,
  useDeliveries,
  useDeliveryRuns,
  useResendRun,
  useRevokeLink,
  useSaveDelivery,
} from '../../api/deliveries'
import { useAvailableTargets } from '../../api/connections'
import { ApiError } from '../../api/errors'
import type { QueryDetail } from '../../api/savedQueries'
import { errorMessage } from '../../app/errorMessage'
import {
  bodyOf,
  type CreatableKind,
  DELIVERY_KINDS,
  type DeliveryForm,
  type DeliveryKind,
  EMPTY,
  type ExportFormat,
  formOf,
} from './deliveryForm'

/** Icono del tipo de envío; ``decorative`` cuando el texto de al lado ya lo dice. */
function KindIcon({ kind, decorative = false }: { kind: DeliveryKind; decorative?: boolean }) {
  const { t } = useTranslation()
  const Icon =
    kind === 'email'
      ? IconMail
      : kind === 'smb'
        ? IconFolder
        : kind === 'rest'
          ? IconWorldUpload
          : IconCloudUpload
  return decorative ? (
    <Icon size={16} aria-hidden />
  ) : (
    <Icon size={16} aria-label={t(`deliveries.kinds.${kind}`)} />
  )
}

const STATUS_COLORS: Record<DeliveryStatus, string> = {
  queued: 'gray',
  running: 'blue',
  success: 'green',
  failed: 'red',
  skipped: 'yellow',
}

interface Props {
  query: QueryDetail
}

/** Envíos del resultado de las ejecuciones planificadas (#100): lista, formulario e historial. */
export function DeliveriesPanel({ query }: Props) {
  const { t } = useTranslation()
  const deliveries = useDeliveries(query.id)
  const [editing, setEditing] = useState<Delivery | CreatableKind | null>(null)
  const creating = typeof editing === 'string' ? editing : null

  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Title order={2} size="h3">
          {t('deliveries.title')}
        </Title>
        {deliveries.data?.can_manage && (
          <Menu position="bottom-end">
            <Menu.Target>
              <Button variant="light" rightSection={<IconChevronDown size={16} />}>
                {t('deliveries.new')}
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              {DELIVERY_KINDS.map((kind) => (
                <Menu.Item
                  key={kind}
                  leftSection={<KindIcon kind={kind} decorative />}
                  onClick={() => setEditing(kind)}
                >
                  {t(`deliveries.newKinds.${kind}`)}
                </Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
        )}
      </Group>
      <Text size="sm" c="dimmed" mb="sm">
        {t('deliveries.intro')}
      </Text>
      {deliveries.isPending ? (
        <Loader size="sm" aria-label={t('deliveries.loading')} />
      ) : deliveries.error ? (
        <Alert color="red">{errorMessage(deliveries.error, t)}</Alert>
      ) : (
        <Stack>
          <Warnings data={deliveries.data} />
          <DeliveryList query={query} data={deliveries.data} onEdit={setEditing} />
          {deliveries.data.items.length > 0 && <RunHistory queryId={query.id} />}
        </Stack>
      )}
      <Modal
        opened={editing !== null}
        onClose={() => setEditing(null)}
        title={
          creating ? t(`deliveries.form.newTitles.${creating}`) : t('deliveries.form.editTitle')
        }
        size="lg"
      >
        {editing !== null && deliveries.data && (
          <DeliveryEditor
            queryId={query.id}
            data={deliveries.data}
            initial={creating ? { ...EMPTY, kind: creating } : formOf(editing as Delivery)}
            deliveryId={creating ? null : (editing as Delivery).id}
            onDone={() => setEditing(null)}
          />
        )}
      </Modal>
    </Card>
  )
}

function Warnings({ data }: { data: Deliveries }) {
  const { t } = useTranslation()
  return (
    <>
      {!data.scheduled && data.items.length > 0 && (
        <Alert color="yellow">{t('deliveries.notScheduled')}</Alert>
      )}
      {!data.mail.enabled && data.items.some((d) => d.kind === 'email') && (
        <Alert color="yellow">{t('deliveries.mailDisabled')}</Alert>
      )}
    </>
  )
}

function DeliveryList({
  query,
  data,
  onEdit,
}: {
  query: QueryDetail
  data: Deliveries
  onEdit: (delivery: Delivery) => void
}) {
  const { t, i18n } = useTranslation()
  const remove = useDeleteDelivery(query.id)
  const [deleting, setDeleting] = useState<Delivery | null>(null)
  if (data.items.length === 0) {
    return (
      <Text size="sm" c="dimmed">
        {t('deliveries.none')}
      </Text>
    )
  }
  const confirmDelete = (delivery: Delivery) => setDeleting(delivery)
  return (
    <>
      <Modal
        opened={deleting !== null}
        onClose={() => setDeleting(null)}
        title={t('deliveries.deleteTitle', { name: deleting?.name ?? '' })}
      >
        <Stack>
          <Text size="sm">{t('deliveries.deleteText')}</Text>
          {remove.error && <Alert color="red">{errorMessage(remove.error, t)}</Alert>}
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setDeleting(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              color="red"
              loading={remove.isPending}
              onClick={() =>
                deleting && remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })
              }
            >
              {t('deliveries.delete')}
            </Button>
          </Group>
        </Stack>
      </Modal>
      <Table.ScrollContainer minWidth={700}>
        <Table striped aria-label={t('deliveries.title')}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('deliveries.columns.name')}</Table.Th>
              <Table.Th>{t('deliveries.columns.recipients')}</Table.Th>
              <Table.Th>{t('deliveries.columns.format')}</Table.Th>
              <Table.Th>{t('deliveries.columns.last')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {data.items.map((d) => {
              const form = formOf(d)
              return (
                <Table.Tr key={d.id}>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap">
                      <KindIcon kind={d.kind} />
                      <Text size="sm">{d.name}</Text>
                      {!d.enabled && (
                        <Badge color="gray" variant="light">
                          {t('deliveries.disabled')}
                        </Badge>
                      )}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    {d.kind === 'email' ? (
                      <>
                        <Text size="sm">{[...form.to, ...form.cc].join(', ')}</Text>
                        {form.bcc.length > 0 && (
                          <Text size="xs" c="dimmed">
                            {t('deliveries.bccCount', { count: form.bcc.length })}
                          </Text>
                        )}
                      </>
                    ) : (
                      <>
                        <Text size="sm">{d.target?.name ?? '—'}</Text>
                        <Text size="xs" c="dimmed" ff="monospace">
                          {[d.target?.address, form.folder].filter(Boolean).join(' › ')}
                        </Text>
                        {d.target && !d.target.is_active && (
                          <Badge color="orange" variant="light">
                            {t('deliveries.targetInactive')}
                          </Badge>
                        )}
                      </>
                    )}
                  </Table.Td>
                  <Table.Td>
                    {t(`deliveries.formats.${d.export_format}`)}
                    {form.zip ? ' (ZIP)' : ''}
                  </Table.Td>
                  <Table.Td>
                    {d.last_run ? (
                      <Group gap={6} wrap="nowrap">
                        <StatusBadge run={d.last_run} />
                        <Text size="xs" c="dimmed">
                          {new Date(d.last_run.created_at).toLocaleString(i18n.language)}
                        </Text>
                      </Group>
                    ) : (
                      <Text size="sm" c="dimmed">
                        {t('deliveries.never')}
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>
                    {data.can_manage && (
                      <Group gap={4} wrap="nowrap" justify="flex-end">
                        <Tooltip label={t('deliveries.edit')}>
                          <ActionIcon
                            variant="subtle"
                            aria-label={t('deliveries.editNamed', { name: d.name })}
                            onClick={() => onEdit(d)}
                          >
                            <IconPencil size={16} />
                          </ActionIcon>
                        </Tooltip>
                        <Tooltip label={t('deliveries.delete')}>
                          <ActionIcon
                            variant="subtle"
                            color="red"
                            aria-label={t('deliveries.deleteNamed', { name: d.name })}
                            onClick={() => confirmDelete(d)}
                          >
                            <IconTrash size={16} />
                          </ActionIcon>
                        </Tooltip>
                      </Group>
                    )}
                  </Table.Td>
                </Table.Tr>
              )
            })}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </>
  )
}

function StatusBadge({ run }: { run: DeliveryRun }) {
  const { t } = useTranslation()
  return (
    <Tooltip label={run.error} disabled={!run.error} multiline maw={500}>
      <Badge color={STATUS_COLORS[run.status]} variant="light">
        {t(`deliveries.status.${run.status}`)}
      </Badge>
    </Tooltip>
  )
}

function problemsOf(error: unknown): string[] {
  return error instanceof ApiError && Array.isArray(error.detail)
    ? error.detail.filter((p): p is string => typeof p === 'string')
    : []
}

function DeliveryEditor({
  queryId,
  data,
  initial,
  deliveryId,
  onDone,
}: {
  queryId: number
  data: Deliveries
  initial: DeliveryForm
  deliveryId: number | null
  onDone: () => void
}) {
  const { t } = useTranslation()
  const save = useSaveDelivery(queryId)
  const [form, setForm] = useState<DeliveryForm>(initial)
  const email = form.kind === 'email'
  const targets = useAvailableTargets(!email)
  const set = <K extends keyof DeliveryForm>(field: K, value: DeliveryForm[K]) =>
    setForm((f) => ({ ...f, [field]: value }))
  const targetOptions = (targets.data ?? [])
    .filter((d) => d.kind === form.kind)
    .map((d) => ({ value: String(d.id), label: `${d.name} (${d.address})` }))
  const variables = [
    '{consulta}',
    '{fecha}',
    '{fecha:%Y%m%d}',
    '{filas}',
    ...data.parameters.map((p) => `{param.${p}}`),
  ].join(' ')
  const domains = data.mail.allowed_domains.length
    ? t('deliveries.form.domains', { domains: data.mail.allowed_domains.join(', ') })
    : ''
  const problems = problemsOf(save.error)
  const addressInput = (field: 'to' | 'cc' | 'bcc' | 'failure_emails', required = false) => (
    <TagsInput
      label={t(`deliveries.form.${field}`)}
      description={field === 'to' ? domains || undefined : undefined}
      placeholder={t('deliveries.form.addressPlaceholder')}
      required={required}
      value={form[field]}
      onChange={(value) => set(field, value.map((v) => v.trim()).filter(Boolean))}
      splitChars={[',', ';', ' ']}
      acceptValueOnBlur
      clearable
    />
  )

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate(
          { id: deliveryId, body: bodyOf(form) },
          {
            onSuccess: () => {
              notifications.show({ color: 'green', message: t('deliveries.saved') })
              onDone()
            },
          },
        )
      }}
    >
      <Stack>
        <TextInput
          label={t('deliveries.form.name')}
          required
          maxLength={100}
          value={form.name}
          onChange={(e) => set('name', e.currentTarget.value)}
        />
        {email ? (
          <>
            {addressInput('to', true)}
            <Group grow align="start">
              {addressInput('cc')}
              {addressInput('bcc')}
            </Group>
            <TextInput
              label={t('deliveries.form.subject')}
              maxLength={300}
              value={form.subject}
              onChange={(e) => set('subject', e.currentTarget.value)}
            />
            <Textarea
              label={t('deliveries.form.body')}
              description={t('deliveries.form.bodyHelp')}
              autosize
              minRows={2}
              maxRows={8}
              maxLength={5000}
              value={form.body}
              onChange={(e) => set('body', e.currentTarget.value)}
            />
          </>
        ) : (
          <>
            {targets.isSuccess && targetOptions.length === 0 && (
              <Alert color="yellow">{t('deliveries.form.noTargets')}</Alert>
            )}
            <Select
              label={t('deliveries.form.target')}
              description={t('deliveries.form.targetHelp')}
              required
              data={targetOptions}
              value={form.target_id}
              onChange={(v) => set('target_id', v)}
              searchable
              nothingFoundMessage={t('deliveries.form.noTargets')}
            />
            {form.kind !== 'rest' && (
              <TextInput
                label={t('deliveries.form.folder')}
                description={t('deliveries.form.folderHelp')}
                placeholder={t('deliveries.form.folderPlaceholder')}
                maxLength={500}
                value={form.folder}
                onChange={(e) => set('folder', e.currentTarget.value)}
              />
            )}
          </>
        )}
        <Group grow align="start">
          <Select
            label={t('deliveries.form.format')}
            data={(['xlsx', 'csv', 'json'] as const).map((f) => ({
              value: f,
              label: t(`deliveries.formats.${f}`),
            }))}
            value={form.export_format}
            onChange={(v) => v && set('export_format', v as ExportFormat)}
            allowDeselect={false}
          />
          {form.export_format === 'csv' && (
            <Stack gap={4}>
              <Text size="sm" fw={500}>
                {t('deliveries.form.delimiter')}
              </Text>
              <SegmentedControl
                aria-label={t('deliveries.form.delimiter')}
                data={[
                  { value: ';', label: t('deliveries.form.semicolon') },
                  { value: ',', label: t('deliveries.form.comma') },
                ]}
                value={form.csv_delimiter}
                onChange={(v) => set('csv_delimiter', v === ',' ? ',' : ';')}
              />
            </Stack>
          )}
        </Group>
        <TextInput
          label={t('deliveries.form.fileName')}
          description={t('deliveries.form.fileNameHelp')}
          placeholder={t('deliveries.form.fileNamePlaceholder')}
          maxLength={300}
          value={form.file_name}
          onChange={(e) => set('file_name', e.currentTarget.value)}
        />
        <Text size="xs" c="dimmed">
          {t('deliveries.form.variables', { variables })}
        </Text>
        {email && (
          <Text size="xs" c="dimmed">
            {data.mail.public_url
              ? t('deliveries.form.sizeLink', {
                  mb: data.mail.max_attachment_mb,
                  days: data.mail.link_days,
                })
              : t('deliveries.form.sizeNoLink', { mb: data.mail.max_attachment_mb })}
          </Text>
        )}
        {!email && (
          <Text size="xs" c="dimmed">
            {t('deliveries.form.atomic')}
          </Text>
        )}
        <Switch
          label={t('deliveries.form.zip')}
          checked={form.zip}
          onChange={(e) => set('zip', e.currentTarget.checked)}
        />
        <Switch
          label={t('deliveries.form.skipEmpty')}
          checked={form.skip_empty}
          onChange={(e) => set('skip_empty', e.currentTarget.checked)}
        />
        {addressInput('failure_emails')}
        <Switch
          label={t('deliveries.form.enabled')}
          checked={form.enabled}
          onChange={(e) => set('enabled', e.currentTarget.checked)}
        />
        {save.error && (
          <Alert color="red" role="alert" title={errorMessage(save.error, t)}>
            {problems.length > 0 && (
              <List size="sm">
                {problems.map((p) => (
                  <List.Item key={p}>{p}</List.Item>
                ))}
              </List>
            )}
          </Alert>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={onDone}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" loading={save.isPending}>
            {t('deliveries.form.save')}
          </Button>
        </Group>
      </Stack>
    </form>
  )
}

function formatSize(bytes: number | null, language: string): string {
  if (bytes === null) return '—'
  const number = new Intl.NumberFormat(language, { maximumFractionDigits: 1 })
  if (bytes < 1024 * 1024) return `${number.format(Math.max(1, bytes / 1024))} KB`
  return `${number.format(bytes / (1024 * 1024))} MB`
}

function RunHistory({ queryId }: { queryId: number }) {
  const { t, i18n } = useTranslation()
  const runs = useDeliveryRuns(queryId)
  const revoke = useRevokeLink(queryId)
  const resend = useResendRun(queryId)
  const deliveries = useDeliveries(queryId)
  const canManage = deliveries.data?.can_manage ?? false
  const number = new Intl.NumberFormat(i18n.language)
  return (
    <Stack gap="xs">
      <Title order={3} size="h4">
        {t('deliveries.history')}
      </Title>
      {revoke.error && <Alert color="red">{errorMessage(revoke.error, t)}</Alert>}
      {resend.error && <Alert color="red">{errorMessage(resend.error, t)}</Alert>}
      {runs.isPending ? (
        <Loader size="sm" aria-label={t('deliveries.loading')} />
      ) : runs.error ? (
        <Alert color="red">{errorMessage(runs.error, t)}</Alert>
      ) : runs.data.length === 0 ? (
        <Text size="sm" c="dimmed">
          {t('deliveries.noRuns')}
        </Text>
      ) : (
        <Table.ScrollContainer minWidth={800}>
          <Table striped aria-label={t('deliveries.history')}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t('deliveries.runColumns.date')}</Table.Th>
                <Table.Th>{t('deliveries.runColumns.delivery')}</Table.Th>
                <Table.Th>{t('deliveries.runColumns.status')}</Table.Th>
                <Table.Th>{t('deliveries.runColumns.attempt')}</Table.Th>
                <Table.Th>{t('deliveries.runColumns.file')}</Table.Th>
                <Table.Th>{t('deliveries.runColumns.rows')}</Table.Th>
                <Table.Th>{t('deliveries.runColumns.size')}</Table.Th>
                <Table.Th>{t('deliveries.runColumns.link')}</Table.Th>
                {canManage && (
                  <Table.Th>
                    <VisuallyHidden>{t('deliveries.runColumns.actions')}</VisuallyHidden>
                  </Table.Th>
                )}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {runs.data.map((r) => (
                <Table.Tr key={r.id}>
                  <Table.Td>
                    {new Date(r.finished_at ?? r.created_at).toLocaleString(i18n.language)}
                  </Table.Td>
                  <Table.Td>{r.delivery_name}</Table.Td>
                  <Table.Td>
                    <StatusBadge run={r} />
                    {r.triggered_by && (
                      <Text size="xs" c="dimmed">
                        {t('deliveries.resentBy', { user: r.triggered_by })}
                      </Text>
                    )}
                    {r.error && (
                      <Text size="xs" c="red" lineClamp={2}>
                        {r.error}
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>{r.attempt}</Table.Td>
                  <Table.Td>
                    <Text size="sm" ff="monospace">
                      {r.file_name ?? '—'}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    {r.row_count === null ? '—' : number.format(r.row_count)}
                    {r.truncated ? ` ${t('deliveries.truncated')}` : ''}
                  </Table.Td>
                  <Table.Td>{formatSize(r.size_bytes, i18n.language)}</Table.Td>
                  <Table.Td>
                    {r.link ? (
                      <Group gap={6} wrap="nowrap">
                        <Text size="xs">
                          {r.link.active
                            ? t('deliveries.link.active', {
                                date: r.link.expires_at
                                  ? new Date(r.link.expires_at).toLocaleDateString(i18n.language)
                                  : '—',
                                count: r.link.downloads,
                              })
                            : t('deliveries.link.inactive', { count: r.link.downloads })}
                        </Text>
                        {r.link.active && canManage && (
                          <Tooltip label={t('deliveries.link.revoke')}>
                            <ActionIcon
                              variant="subtle"
                              color="red"
                              size="sm"
                              aria-label={t('deliveries.link.revoke')}
                              loading={revoke.isPending && revoke.variables === r.id}
                              onClick={() => revoke.mutate(r.id)}
                            >
                              <IconLinkOff size={14} />
                            </ActionIcon>
                          </Tooltip>
                        )}
                      </Group>
                    ) : r.detail?.attached === true ? (
                      <Text size="xs" c="dimmed">
                        {t('deliveries.link.attached')}
                      </Text>
                    ) : typeof r.detail?.path === 'string' ? (
                      <Text size="xs" c="dimmed" ff="monospace" style={{ wordBreak: 'break-all' }}>
                        {r.detail.path}
                      </Text>
                    ) : (
                      '—'
                    )}
                  </Table.Td>
                  {canManage && (
                    <Table.Td>
                      {r.status !== 'queued' && r.status !== 'running' && (
                        <Tooltip label={t('deliveries.resend', { name: r.delivery_name })}>
                          <ActionIcon
                            variant="subtle"
                            size="sm"
                            aria-label={t('deliveries.resend', { name: r.delivery_name })}
                            loading={resend.isPending && resend.variables === r.id}
                            onClick={() =>
                              resend.mutate(r.id, {
                                onSuccess: () =>
                                  notifications.show({
                                    color: 'green',
                                    message: t('deliveries.resendQueued'),
                                  }),
                              })
                            }
                          >
                            <IconSend size={14} />
                          </ActionIcon>
                        </Tooltip>
                      )}
                    </Table.Td>
                  )}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Stack>
  )
}
