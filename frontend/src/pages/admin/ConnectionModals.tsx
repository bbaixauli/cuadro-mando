import {
  Alert,
  Button,
  Fieldset,
  Group,
  Modal,
  NumberInput,
  PasswordInput,
  Radio,
  Select,
  Stack,
  Switch,
  Text,
  Textarea,
  TextInput,
} from '@mantine/core'
import { useForm } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import { IconAlertTriangle, IconPlugConnected } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import {
  type Connection,
  type Credential,
  type DiagnosisStep,
  type CredentialCreate,
  DEFAULT_PORTS,
  type DeletableKind,
  ENGINES,
  type Server,
  type ServerEngine,
  TLS_MODES,
  type TlsMode,
  useCredentials,
  useDelete,
  useSaveConnection,
  useSaveCredential,
  useSaveServer,
  useServers,
  useTestConnection,
  useTestServer,
} from '../../api/connections'
import { DiagnosisSteps } from '../../components/DiagnosisSteps'
import { FormActions, FormError } from '../../components/FormParts'

/** Modal de alta (``item`` = 'new') o edición; cerrado con ``null``. */
type Editing<T> = T | 'new' | null

function useSavedNotice() {
  const { t } = useTranslation()
  return () => notifications.show({ color: 'green', message: t('connections.saved') })
}

/** Resultado de «probar conexión» o «probar servidor»: resumen y, debajo, los pasos. */
export interface TestOutcome {
  ok: boolean
  duration_ms: number
  server_version?: string | null
  error?: string | null
  hint?: string | null
  steps?: DiagnosisStep[]
}

export function TestResultAlert({
  result,
  subject = 'connection',
}: {
  result: TestOutcome | undefined
  subject?: 'connection' | 'server'
}) {
  const { t } = useTranslation()
  if (!result) return null
  const steps = result.steps ?? []
  const warned = steps.some((s) => s.status === 'warning')
  const keys = subject === 'server' ? 'connections.server' : 'connections'
  return (
    <Stack gap="sm">
      {result.ok ? (
        <Alert
          color={warned ? 'orange' : 'green'}
          title={t(warned ? `${keys}.testWarnings` : `${keys}.testOk`, { ms: result.duration_ms })}
        >
          {result.server_version}
        </Alert>
      ) : (
        <Alert color="red" title={t(`${keys}.testFailed`)} role="alert">
          {result.error && <Text size="sm">{result.error}</Text>}
          {result.hint && (
            <Text size="sm" mt={4} style={{ whiteSpace: 'pre-line' }}>
              {result.hint}
            </Text>
          )}
        </Alert>
      )}
      <DiagnosisSteps steps={steps} />
    </Stack>
  )
}

// --- Servidores ------------------------------------------------------------------------------

interface ServerValues {
  name: string
  description: string
  engine: ServerEngine
  host: string
  port: number | string
  database: string
  oracle_target: 'service' | 'sid'
  tls_mode: TlsMode
  ca_cert: string
}

export function ServerModal({ server, onClose }: { server: Editing<Server>; onClose: () => void }) {
  const { t } = useTranslation()
  const title = server === 'new' ? t('connections.server.create') : t('connections.server.edit')
  return (
    <Modal opened={server !== null} onClose={onClose} title={title} size="lg">
      {server !== null && (
        <ServerForm
          key={server === 'new' ? 'new' : server.id}
          server={server === 'new' ? null : server}
          onClose={onClose}
        />
      )}
    </Modal>
  )
}

function ServerForm({ server, onClose }: { server: Server | null; onClose: () => void }) {
  const { t } = useTranslation()
  const save = useSaveServer()
  const test = useTestServer()
  const saved = useSavedNotice()
  const required = (v: string) => (v.trim() ? null : t('auth.required'))
  const form = useForm<ServerValues>({
    initialValues: {
      name: server?.name ?? '',
      description: server?.description ?? '',
      engine: server?.engine ?? 'postgresql',
      host: server?.host ?? '',
      port: server?.port ?? DEFAULT_PORTS.postgresql,
      database: server?.database ?? '',
      oracle_target: server?.use_sid ? 'sid' : 'service',
      tls_mode: server?.tls_mode ?? 'disable',
      ca_cert: server?.ca_cert ?? '',
    },
    validate: { name: required, host: required, database: required },
    onValuesChange: () => test.reset(),
  })
  const engine = form.values.engine
  const target = (v: ServerValues) => ({
    engine: v.engine,
    host: v.host.trim(),
    port: typeof v.port === 'number' ? v.port : DEFAULT_PORTS[v.engine],
    database: v.database.trim(),
    use_sid: v.engine === 'oracle' && v.oracle_target === 'sid',
    tls_mode: v.tls_mode,
    ca_cert: v.ca_cert.trim() || null,
  })

  return (
    <form
      onSubmit={form.onSubmit((v) =>
        save.mutate(
          {
            id: server?.id,
            body: {
              name: v.name.trim(),
              description: v.description.trim() || null,
              ...target(v),
            },
          },
          {
            onSuccess: () => {
              saved()
              onClose()
            },
          },
        ),
      )}
    >
      <Stack>
        <FormError error={save.error ?? test.error} />
        <TextInput label={t('connections.name')} {...form.getInputProps('name')} />
        <Textarea
          label={t('connections.description')}
          autosize
          {...form.getInputProps('description')}
        />
        <Select
          label={t('connections.server.engine')}
          data={ENGINES.map((e) => ({ value: e, label: t(`connections.server.engines.${e}`) }))}
          allowDeselect={false}
          {...form.getInputProps('engine')}
          onChange={(value) => {
            const next = (value ?? 'postgresql') as ServerEngine
            // Cambia el puerto si seguía siendo el del motor anterior.
            if (form.values.port === DEFAULT_PORTS[engine]) {
              form.setFieldValue('port', DEFAULT_PORTS[next])
            }
            form.setFieldValue('engine', next)
          }}
        />
        <Group grow align="start">
          <TextInput label={t('connections.server.host')} {...form.getInputProps('host')} />
          <NumberInput
            label={t('connections.server.port')}
            min={1}
            max={65535}
            allowDecimal={false}
            maw={140}
            {...form.getInputProps('port')}
          />
        </Group>
        {engine === 'oracle' && (
          <Radio.Group
            label={t('connections.server.oracleTarget')}
            {...form.getInputProps('oracle_target')}
          >
            <Group mt="xs">
              <Radio value="service" label={t('connections.server.serviceName')} />
              <Radio value="sid" label={t('connections.server.sid')} />
            </Group>
          </Radio.Group>
        )}
        <TextInput
          label={
            engine !== 'oracle'
              ? t('connections.server.database')
              : form.values.oracle_target === 'sid'
                ? t('connections.server.sid')
                : t('connections.server.serviceName')
          }
          description={
            engine === 'oracle'
              ? t(`connections.server.${form.values.oracle_target}Help`)
              : undefined
          }
          {...form.getInputProps('database')}
        />
        <Select
          label={t('connections.server.tls')}
          data={TLS_MODES.map((m) => ({ value: m, label: t(`connections.server.tlsModes.${m}`) }))}
          allowDeselect={false}
          {...form.getInputProps('tls_mode')}
        />
        {form.values.tls_mode === 'require' && (
          <Alert color="orange" icon={<IconAlertTriangle size={16} />}>
            {t('connections.server.insecureHelp')}
          </Alert>
        )}
        {form.values.tls_mode !== 'disable' && (
          <Textarea
            label={t('connections.server.caCert')}
            description={t('connections.server.caCertHelp')}
            placeholder="-----BEGIN CERTIFICATE-----"
            autosize
            minRows={3}
            maxRows={10}
            styles={{ input: { fontFamily: 'monospace', fontSize: 12 } }}
            {...form.getInputProps('ca_cert')}
          />
        )}
        <TestResultAlert result={test.data} subject="server" />
        <Group justify="space-between">
          <Button
            variant="light"
            leftSection={<IconPlugConnected size={16} />}
            disabled={!form.values.host.trim() || !form.values.database.trim()}
            loading={test.isPending}
            onClick={() => test.mutate(target(form.values))}
          >
            {t('connections.server.test')}
          </Button>
          <FormActions onCancel={onClose} loading={save.isPending} />
        </Group>
      </Stack>
    </form>
  )
}

// --- Credenciales ----------------------------------------------------------------------------

interface CredentialValues {
  name: string
  description: string
  username: string
  password: string
}

export function CredentialModal({
  credential,
  onClose,
}: {
  credential: Editing<Credential>
  onClose: () => void
}) {
  const { t } = useTranslation()
  const title =
    credential === 'new' ? t('connections.credential.create') : t('connections.credential.edit')
  return (
    <Modal opened={credential !== null} onClose={onClose} title={title}>
      {credential !== null && (
        <CredentialForm
          key={credential === 'new' ? 'new' : credential.id}
          credential={credential === 'new' ? null : credential}
          onClose={onClose}
        />
      )}
    </Modal>
  )
}

function CredentialForm({
  credential,
  onClose,
}: {
  credential: Credential | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  const save = useSaveCredential()
  const saved = useSavedNotice()
  const isNew = credential === null
  const required = (v: string) => (v.trim() ? null : t('auth.required'))
  const form = useForm<CredentialValues>({
    initialValues: {
      name: credential?.name ?? '',
      description: credential?.description ?? '',
      username: credential?.username ?? '',
      password: '',
    },
    validate: {
      name: required,
      username: required,
      password: (v) => (isNew && !v ? t('auth.required') : null),
    },
  })

  return (
    <form
      onSubmit={form.onSubmit((v) =>
        save.mutate(
          {
            id: credential?.id,
            body: {
              name: v.name.trim(),
              description: v.description.trim() || null,
              username: v.username.trim(),
              ...(v.password ? { password: v.password } : {}),
            } as CredentialCreate,
          },
          {
            onSuccess: () => {
              saved()
              onClose()
            },
          },
        ),
      )}
    >
      <Stack>
        <FormError error={save.error} />
        <TextInput label={t('connections.name')} {...form.getInputProps('name')} />
        <Textarea
          label={t('connections.description')}
          autosize
          {...form.getInputProps('description')}
        />
        <TextInput
          label={t('connections.credential.username')}
          autoComplete="off"
          {...form.getInputProps('username')}
        />
        <PasswordInput
          label={t('connections.credential.password')}
          description={
            isNew
              ? t('connections.credential.passwordHelp')
              : t('connections.credential.passwordKeep')
          }
          autoComplete="new-password"
          {...form.getInputProps('password')}
        />
        <FormActions onCancel={onClose} loading={save.isPending} />
      </Stack>
    </form>
  )
}

// --- Conexiones ------------------------------------------------------------------------------

interface ConnectionValues {
  name: string
  description: string
  server_id: string | null
  credential_id: string | null
  default_schema: string
  is_active: boolean
  max_concurrency: number | string
  query_timeout_seconds: number | string
  max_rows: number | string
}

/** Valor de un NumberInput opcional: vacío ⇒ null (se usa el valor por defecto). */
const optionalNumber = (v: number | string) => (typeof v === 'number' ? v : null)

export function ConnectionModal({
  connection,
  onClose,
}: {
  connection: Editing<Connection>
  onClose: () => void
}) {
  const { t } = useTranslation()
  const title =
    connection === 'new' ? t('connections.connection.create') : t('connections.connection.edit')
  return (
    <Modal opened={connection !== null} onClose={onClose} title={title} size="lg">
      {connection !== null && (
        <ConnectionForm
          key={connection === 'new' ? 'new' : connection.id}
          connection={connection === 'new' ? null : connection}
          onClose={onClose}
        />
      )}
    </Modal>
  )
}

function ConnectionForm({
  connection,
  onClose,
}: {
  connection: Connection | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  const servers = useServers()
  const credentials = useCredentials()
  const save = useSaveConnection()
  const test = useTestConnection()
  const saved = useSavedNotice()
  const required = (v: string | null) => (v?.trim() ? null : t('auth.required'))
  const form = useForm<ConnectionValues>({
    initialValues: {
      name: connection?.name ?? '',
      description: connection?.description ?? '',
      server_id: connection ? String(connection.server.id) : null,
      credential_id: connection?.credential ? String(connection.credential.id) : null,
      default_schema: connection?.default_schema ?? '',
      is_active: connection?.is_active ?? true,
      max_concurrency: connection?.max_concurrency ?? '',
      query_timeout_seconds: connection?.query_timeout_seconds ?? '',
      max_rows: connection?.max_rows ?? '',
    },
    validate: { name: required, server_id: required, credential_id: required },
    onValuesChange: () => test.reset(),
  })
  const { server_id, credential_id } = form.values
  const noOptions =
    servers.data && credentials.data && (!servers.data.length || !credentials.data.length)

  return (
    <form
      onSubmit={form.onSubmit((v) =>
        save.mutate(
          {
            id: connection?.id,
            body: {
              name: v.name.trim(),
              description: v.description.trim() || null,
              server_id: Number(v.server_id),
              credential_id: Number(v.credential_id),
              default_schema: v.default_schema.trim() || null,
              is_active: v.is_active,
              max_concurrency: optionalNumber(v.max_concurrency),
              query_timeout_seconds: optionalNumber(v.query_timeout_seconds),
              max_rows: optionalNumber(v.max_rows),
            },
          },
          {
            onSuccess: () => {
              saved()
              onClose()
            },
          },
        ),
      )}
    >
      <Stack>
        {noOptions && (
          <Alert color="yellow">{t('connections.connection.needsServerAndCredential')}</Alert>
        )}
        <FormError error={save.error ?? test.error} />
        <TextInput label={t('connections.name')} {...form.getInputProps('name')} />
        <Textarea
          label={t('connections.description')}
          autosize
          {...form.getInputProps('description')}
        />
        <Select
          label={t('connections.connection.server')}
          data={(servers.data ?? []).map((s) => ({
            value: String(s.id),
            label: `${s.name} (${t(`connections.server.engines.${s.engine}`)})`,
          }))}
          searchable
          {...form.getInputProps('server_id')}
        />
        <Select
          label={t('connections.connection.credential')}
          data={(credentials.data ?? []).map((c) => ({
            value: String(c.id),
            label: `${c.name} (${c.username})`,
          }))}
          searchable
          {...form.getInputProps('credential_id')}
        />
        <TextInput
          label={t('connections.connection.schema')}
          description={t('connections.connection.schemaHelp')}
          {...form.getInputProps('default_schema')}
        />
        <Switch
          label={t('connections.connection.active')}
          description={t('connections.connection.activeHelp')}
          {...form.getInputProps('is_active', { type: 'checkbox' })}
        />
        <Fieldset legend={t('connections.connection.limits')}>
          <Text size="xs" c="dimmed" mb="xs">
            {t('connections.connection.limitsHelp')}
          </Text>
          <Group grow align="start">
            <NumberInput
              label={t('connections.connection.maxConcurrency')}
              min={1}
              max={100}
              allowDecimal={false}
              {...form.getInputProps('max_concurrency')}
            />
            <NumberInput
              label={t('connections.connection.queryTimeout')}
              min={1}
              max={86400}
              allowDecimal={false}
              {...form.getInputProps('query_timeout_seconds')}
            />
            <NumberInput
              label={t('connections.connection.maxRows')}
              min={1}
              allowDecimal={false}
              thousandSeparator="."
              decimalSeparator=","
              {...form.getInputProps('max_rows')}
            />
          </Group>
        </Fieldset>
        <TestResultAlert result={test.data} />
        <Group justify="space-between">
          <Button
            variant="light"
            leftSection={<IconPlugConnected size={16} />}
            disabled={!server_id || !credential_id}
            loading={test.isPending}
            onClick={() =>
              test.mutate({
                server_id: Number(server_id),
                credential_id: Number(credential_id),
                default_schema: form.values.default_schema.trim() || null,
              })
            }
          >
            {t('connections.test')}
          </Button>
          <FormActions onCancel={onClose} loading={save.isPending} />
        </Group>
      </Stack>
    </form>
  )
}

// --- Borrado ---------------------------------------------------------------------------------

export interface DeleteTarget {
  kind: DeletableKind
  id: number
  name: string
}

export function DeleteModal({
  target,
  onClose,
}: {
  target: DeleteTarget | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  const remove = useDelete()
  const close = () => {
    remove.reset()
    onClose()
  }
  return (
    <Modal opened={target !== null} onClose={close} title={t('connections.delete')}>
      {target && (
        <Stack>
          <FormError error={remove.error} />
          <Text>{t('connections.confirmDelete', { name: target.name })}</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={close}>
              {t('common.cancel')}
            </Button>
            <Button
              color="red"
              loading={remove.isPending}
              onClick={() =>
                remove.mutate(target, {
                  onSuccess: () => {
                    notifications.show({ color: 'green', message: t('connections.deleted') })
                    close()
                  },
                })
              }
            >
              {t('common.delete')}
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  )
}
