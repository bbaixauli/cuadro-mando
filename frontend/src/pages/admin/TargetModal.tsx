import {
  Alert,
  Button,
  Group,
  Modal,
  NumberInput,
  Select,
  Stack,
  Switch,
  Text,
  Textarea,
  TextInput,
} from '@mantine/core'
import { type UseFormReturnType, useForm } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import { IconCheck, IconPlugConnected } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import {
  DEFAULT_TARGET_PORTS,
  type DeliveryTarget,
  REST_AUTHS,
  type RestAuth,
  type DeliveryTargetIn,
  type FileTargetKind,
  TARGET_KINDS,
  useCredentials,
  useSaveTarget,
  useTestTarget,
} from '../../api/connections'
import { FormActions, FormError } from '../../components/FormParts'
import { TestResultAlert } from './ConnectionModals'
import { formatHeaders, parseHeaders } from './restHeaders'

interface TargetValues {
  name: string
  description: string
  kind: FileTargetKind
  address: string
  credential_id: string | null
  is_active: boolean
  // Carpeta de red
  port: number | string
  encrypt: boolean
  // FTP
  tls: boolean
  tls_verify: boolean
  ca_pem: string
  passive: boolean
  // SFTP
  host_key: string
  // REST (tls_verify y ca_pem, como en FTP)
  method: 'POST' | 'PUT'
  body: 'multipart' | 'file'
  field_name: string
  auth: RestAuth
  api_key_name: string
  api_key_in: 'header' | 'query'
  token_url: string
  scope: string
  headers: string
  proxy: string
  test_path: string
  timeout_seconds: number | string
}

/** Lo mismo que comprueba el servidor (``deliveries/smb.py``, ``ftp.py`` y ``sftp.py``). */
const ADDRESS: Record<FileTargetKind, RegExp> = {
  smb: /^[\\/]{2}[^\\/\s]+[\\/]+[^\\/]+/,
  ftp: /^ftp:\/\/[^/@\s:]+(:\d+)?(\/.*)?$/,
  sftp: /^sftp:\/\/[^/@\s:]+(:\d+)?(\/.*)?$/,
  rest: /^https?:\/\/[^/@\s#]+(\/[^\s#]*)?$/,
}

const text = (value: unknown, fallback = '') => (typeof value === 'string' ? value : fallback)

function valuesOf(target: DeliveryTarget | null): TargetValues {
  const o = (target?.options ?? {}) as Record<string, unknown>
  const kind = (TARGET_KINDS as readonly string[]).includes(target?.kind ?? '')
    ? (target!.kind as FileTargetKind)
    : 'smb'
  return {
    name: target?.name ?? '',
    description: target?.description ?? '',
    kind,
    address: target?.address ?? '',
    credential_id: target?.credential ? String(target.credential.id) : null,
    is_active: target?.is_active ?? true,
    port: typeof o.port === 'number' ? o.port : DEFAULT_TARGET_PORTS.smb,
    encrypt: o.encrypt === true,
    tls: o.tls !== false,
    tls_verify: o.tls_verify !== false,
    ca_pem: typeof o.ca_pem === 'string' ? o.ca_pem : '',
    passive: o.passive !== false,
    host_key: text(o.host_key),
    method: o.method === 'PUT' ? 'PUT' : 'POST',
    body: o.body === 'file' ? 'file' : 'multipart',
    field_name: text(o.field_name, 'file'),
    auth: (REST_AUTHS as string[]).includes(text(o.auth)) ? (o.auth as RestAuth) : 'none',
    api_key_name: text(o.api_key_name, 'X-API-Key'),
    api_key_in: o.api_key_in === 'query' ? 'query' : 'header',
    token_url: text(o.token_url),
    scope: text(o.scope),
    headers: formatHeaders(o.headers as Record<string, string> | undefined),
    proxy: text(o.proxy),
    test_path: text(o.test_path),
    timeout_seconds: typeof o.timeout_seconds === 'number' ? o.timeout_seconds : 120,
  }
}

const needsCredential = (v: TargetValues) => v.kind !== 'rest' || v.auth !== 'none'

function optionsOf(v: TargetValues): Record<string, unknown> {
  if (v.kind === 'ftp') {
    return {
      tls: v.tls,
      tls_verify: v.tls_verify,
      ca_pem: v.ca_pem.trim() || null,
      passive: v.passive,
    }
  }
  if (v.kind === 'sftp') return { host_key: v.host_key.trim() || null }
  if (v.kind === 'rest') {
    return {
      method: v.method,
      body: v.body,
      field_name: v.field_name.trim() || 'file',
      auth: v.auth,
      api_key_name: v.api_key_name.trim() || 'X-API-Key',
      api_key_in: v.api_key_in,
      token_url: v.auth === 'oauth2' ? v.token_url.trim() || null : null,
      scope: v.auth === 'oauth2' ? v.scope.trim() || null : null,
      headers: parseHeaders(v.headers),
      proxy: v.proxy.trim() || null,
      tls_verify: v.tls_verify,
      ca_pem: v.ca_pem.trim() || null,
      test_path: v.test_path.trim() || null,
      timeout_seconds: typeof v.timeout_seconds === 'number' ? v.timeout_seconds : 120,
    }
  }
  return {
    port: typeof v.port === 'number' ? v.port : DEFAULT_TARGET_PORTS.smb,
    encrypt: v.encrypt,
  }
}

/** Alta (``'new'``) o edición de un destino de los envíos; cerrado con ``null``. */
export function TargetModal({
  target,
  onClose,
}: {
  target: DeliveryTarget | 'new' | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  const title = target === 'new' ? t('connections.target.create') : t('connections.target.edit')
  return (
    <Modal opened={target !== null} onClose={onClose} title={title} size="lg">
      {target !== null && (
        <TargetForm
          key={target === 'new' ? 'new' : target.id}
          target={target === 'new' ? null : target}
          onClose={onClose}
        />
      )}
    </Modal>
  )
}

function TargetForm({ target, onClose }: { target: DeliveryTarget | null; onClose: () => void }) {
  const { t } = useTranslation()
  const save = useSaveTarget()
  const test = useTestTarget()
  const credentials = useCredentials()
  const required = (v: string) => (v.trim() ? null : t('auth.required'))
  const form = useForm<TargetValues>({
    initialValues: valuesOf(target),
    validate: {
      name: required,
      address: (v, values) =>
        !v.trim()
          ? t('auth.required')
          : ADDRESS[values.kind].test(v.trim())
            ? null
            : t(`connections.target.addressInvalid.${values.kind}`),
      credential_id: (v, values) => (v || !needsCredential(values) ? null : t('auth.required')),
      token_url: (v, values) =>
        values.kind === 'rest' && values.auth === 'oauth2' && !v.trim() ? t('auth.required') : null,
      test_path: (v, values) =>
        values.kind === 'rest' && v.trim() && !v.trim().startsWith('/')
          ? t('connections.target.testPathInvalid')
          : null,
    },
    onValuesChange: (values, previous) => {
      // Aceptar la huella no invalida la prueba que la ha mostrado.
      if (values.host_key === previous.host_key) test.reset()
    },
  })
  const kind = form.values.kind
  const credentialOptions = (credentials.data ?? [])
    .filter((c) => kind === 'sftp' || c.kind === 'password')
    .map((c) => ({
      value: String(c.id),
      label: `${c.name} (${c.username})${c.kind === 'ssh_key' ? ` · ${t('connections.credential.sshBadge')}` : ''}`,
    }))
  const offered = test.data?.steps.find((s) => s.key === 'host_key')?.detail?.fingerprint
  const fingerprint = typeof offered === 'string' ? offered : null
  const savedKey = valuesOf(target).host_key

  const runTest = () => {
    if (form.validate().hasErrors) return
    const v = form.getValues()
    test.mutate({
      kind: v.kind,
      address: v.address.trim(),
      credential_id: v.credential_id ? Number(v.credential_id) : null,
      options: optionsOf(v),
    })
  }

  const submit = (v: TargetValues) => {
    const body: DeliveryTargetIn = {
      name: v.name.trim(),
      description: v.description.trim() || null,
      kind: v.kind,
      address: v.address.trim(),
      credential_id: v.credential_id ? Number(v.credential_id) : null,
      options: optionsOf(v),
      is_active: v.is_active,
    }
    save.mutate(
      { id: target?.id, body },
      {
        onSuccess: () => {
          notifications.show({ color: 'green', message: t('connections.saved') })
          onClose()
        },
      },
    )
  }

  return (
    <form onSubmit={form.onSubmit(submit)}>
      <Stack>
        <FormError error={save.error} />
        <TextInput label={t('connections.name')} {...form.getInputProps('name')} />
        <Textarea
          label={t('connections.description')}
          autosize
          {...form.getInputProps('description')}
        />
        <Select
          label={t('connections.target.kind')}
          data={TARGET_KINDS.map((k) => ({ value: k, label: t(`deliveries.kinds.${k}`) }))}
          allowDeselect={false}
          disabled={(target?.delivery_count ?? 0) > 0}
          {...form.getInputProps('kind')}
        />
        <TextInput
          label={t('connections.target.address')}
          description={t(`connections.target.addressHelp.${kind}`)}
          placeholder={t(`connections.target.addressPlaceholder.${kind}`)}
          {...form.getInputProps('address')}
        />
        <Select
          label={t('connections.connection.credential')}
          description={t(`connections.target.credentialHelp.${kind}`)}
          data={credentialOptions}
          searchable
          clearable={!needsCredential(form.values)}
          {...form.getInputProps('credential_id')}
        />
        {kind === 'rest' && <RestTargetFields form={form} />}
        {kind === 'smb' && (
          <Group grow align="flex-start">
            <NumberInput
              label={t('connections.server.port')}
              min={1}
              max={65535}
              {...form.getInputProps('port')}
            />
            <Switch
              mt="xl"
              label={t('connections.target.encrypt')}
              description={t('connections.target.encryptHelp')}
              {...form.getInputProps('encrypt', { type: 'checkbox' })}
            />
          </Group>
        )}
        {kind === 'ftp' && (
          <>
            <Switch
              label={t('connections.target.tls')}
              description={t('connections.target.tlsHelp')}
              {...form.getInputProps('tls', { type: 'checkbox' })}
            />
            {form.values.tls && (
              <>
                <Switch
                  label={t('connections.target.tlsVerify')}
                  {...form.getInputProps('tls_verify', { type: 'checkbox' })}
                />
                <Textarea
                  label={t('connections.target.caPem')}
                  description={t('connections.target.caPemHelp')}
                  placeholder="-----BEGIN CERTIFICATE-----"
                  autosize
                  minRows={2}
                  maxRows={8}
                  styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
                  {...form.getInputProps('ca_pem')}
                />
              </>
            )}
            <Switch
              label={t('connections.target.passive')}
              description={t('connections.target.passiveHelp')}
              {...form.getInputProps('passive', { type: 'checkbox' })}
            />
          </>
        )}
        {kind === 'sftp' && (
          <TextInput
            label={t('connections.target.hostKey')}
            description={t('connections.target.hostKeyHelp')}
            placeholder="SHA256:"
            styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
            {...form.getInputProps('host_key')}
          />
        )}
        <Switch
          label={t('connections.target.active')}
          description={t('connections.target.activeHelp')}
          {...form.getInputProps('is_active', { type: 'checkbox' })}
        />
        <TestResultAlert result={test.data} subject="target" />
        {kind === 'sftp' && fingerprint && fingerprint !== form.values.host_key.trim() && (
          <Button
            variant="light"
            leftSection={<IconCheck size={16} />}
            onClick={() => form.setFieldValue('host_key', fingerprint)}
          >
            {t('connections.target.acceptHostKey', { fingerprint })}
          </Button>
        )}
        {kind === 'sftp' &&
          fingerprint &&
          fingerprint === form.values.host_key.trim() &&
          fingerprint !== savedKey && (
            <Text size="sm" c="dimmed">
              {t('connections.target.hostKeyAccepted')}
            </Text>
          )}
        {test.isError && (
          <Alert color="red" role="alert">
            {test.error.message}
          </Alert>
        )}
        <Group justify="space-between">
          <Button
            variant="default"
            leftSection={<IconPlugConnected size={16} />}
            loading={test.isPending}
            onClick={runTest}
          >
            {t('connections.target.test')}
          </Button>
          <FormActions onCancel={onClose} loading={save.isPending} />
        </Group>
      </Stack>
    </form>
  )
}

/** Campos de un destino REST: cómo se envía el fichero, autenticación, cabeceras, TLS y prueba. */
function RestTargetFields({ form }: { form: UseFormReturnType<TargetValues> }) {
  const { t } = useTranslation()
  const v = form.values
  return (
    <>
      <Group grow align="flex-start">
        <Select
          label={t('connections.target.method')}
          data={['POST', 'PUT']}
          allowDeselect={false}
          {...form.getInputProps('method')}
        />
        <Select
          label={t('connections.target.body')}
          description={t(`connections.target.bodyHelp.${v.body}`)}
          data={(['multipart', 'file'] as const).map((b) => ({
            value: b,
            label: t(`connections.target.bodies.${b}`),
          }))}
          allowDeselect={false}
          {...form.getInputProps('body')}
        />
      </Group>
      {v.body === 'multipart' && (
        <TextInput
          label={t('connections.target.fieldName')}
          {...form.getInputProps('field_name')}
        />
      )}
      <Select
        label={t('connections.server.rest.auth')}
        description={t(`connections.target.restAuthHelp.${v.auth}`)}
        data={REST_AUTHS.map((a) => ({ value: a, label: t(`connections.server.rest.auths.${a}`) }))}
        allowDeselect={false}
        {...form.getInputProps('auth')}
      />
      {v.auth === 'api_key' && (
        <Group grow align="flex-start">
          <TextInput
            label={t('connections.server.rest.apiKeyName')}
            {...form.getInputProps('api_key_name')}
          />
          <Select
            label={t('connections.server.rest.apiKeyIn')}
            data={[
              { value: 'header', label: t('connections.server.rest.apiKeyInHeader') },
              { value: 'query', label: t('connections.server.rest.apiKeyInQuery') },
            ]}
            allowDeselect={false}
            {...form.getInputProps('api_key_in')}
          />
        </Group>
      )}
      {v.auth === 'oauth2' && (
        <Group grow align="flex-start">
          <TextInput
            label={t('connections.server.rest.tokenUrl')}
            placeholder="https://login.ejemplo.es/oauth2/token"
            {...form.getInputProps('token_url')}
          />
          <TextInput label={t('connections.server.rest.scope')} {...form.getInputProps('scope')} />
        </Group>
      )}
      <Textarea
        label={t('connections.server.rest.headers')}
        description={t('connections.server.rest.headersHelp')}
        placeholder="X-Origen: cuadro-mando"
        autosize
        minRows={2}
        styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
        {...form.getInputProps('headers')}
      />
      <Group grow align="flex-start">
        <TextInput
          label={t('connections.target.testPath')}
          description={t('connections.target.testPathHelp')}
          placeholder="/api/salud"
          {...form.getInputProps('test_path')}
        />
        <NumberInput
          label={t('connections.target.timeout')}
          min={5}
          max={900}
          {...form.getInputProps('timeout_seconds')}
        />
      </Group>
      <TextInput
        label={t('connections.server.rest.proxy')}
        placeholder="http://proxy.ejemplo.es:3128"
        {...form.getInputProps('proxy')}
      />
      {v.address.trim().startsWith('https://') && (
        <>
          <Switch
            label={t('connections.target.tlsVerify')}
            {...form.getInputProps('tls_verify', { type: 'checkbox' })}
          />
          <Textarea
            label={t('connections.target.caPem')}
            description={t('connections.target.caPemHelp')}
            placeholder="-----BEGIN CERTIFICATE-----"
            autosize
            minRows={2}
            maxRows={8}
            styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
            {...form.getInputProps('ca_pem')}
          />
        </>
      )}
    </>
  )
}
