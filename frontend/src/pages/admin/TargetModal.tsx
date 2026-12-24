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
import { useForm } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import { IconCheck, IconPlugConnected } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import {
  DEFAULT_TARGET_PORTS,
  type DeliveryTarget,
  type DeliveryTargetIn,
  type FileTargetKind,
  TARGET_KINDS,
  useCredentials,
  useSaveTarget,
  useTestTarget,
} from '../../api/connections'
import { FormActions, FormError } from '../../components/FormParts'
import { TestResultAlert } from './ConnectionModals'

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
}

/** Lo mismo que comprueba el servidor (``deliveries/smb.py``, ``ftp.py`` y ``sftp.py``). */
const ADDRESS: Record<FileTargetKind, RegExp> = {
  smb: /^[\\/]{2}[^\\/\s]+[\\/]+[^\\/]+/,
  ftp: /^ftp:\/\/[^/@\s:]+(:\d+)?(\/.*)?$/,
  sftp: /^sftp:\/\/[^/@\s:]+(:\d+)?(\/.*)?$/,
}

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
    host_key: typeof o.host_key === 'string' ? o.host_key : '',
  }
}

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
      credential_id: (v) => (v ? null : t('auth.required')),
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
      credential_id: Number(v.credential_id),
      options: optionsOf(v),
    })
  }

  const submit = (v: TargetValues) => {
    const body: DeliveryTargetIn = {
      name: v.name.trim(),
      description: v.description.trim() || null,
      kind: v.kind,
      address: v.address.trim(),
      credential_id: Number(v.credential_id),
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
          {...form.getInputProps('credential_id')}
        />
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
