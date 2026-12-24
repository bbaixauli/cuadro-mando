import {
  Alert,
  Button,
  Group,
  Modal,
  NumberInput,
  Select,
  Stack,
  Switch,
  Textarea,
  TextInput,
} from '@mantine/core'
import { useForm } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import { IconPlugConnected } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import {
  DEFAULT_SMB_PORT,
  type DeliveryTarget,
  type DeliveryTargetIn,
  TARGET_KINDS,
  type TargetKind,
  useCredentials,
  useSaveTarget,
  useTestTarget,
} from '../../api/connections'
import { FormActions, FormError } from '../../components/FormParts'
import { TestResultAlert } from './ConnectionModals'

interface TargetValues {
  name: string
  description: string
  kind: TargetKind
  address: string
  credential_id: string | null
  port: number | string
  encrypt: boolean
  is_active: boolean
}

function valuesOf(target: DeliveryTarget | null): TargetValues {
  const o = (target?.options ?? {}) as Record<string, unknown>
  return {
    name: target?.name ?? '',
    description: target?.description ?? '',
    kind: target?.kind ?? 'smb',
    address: target?.address ?? '',
    credential_id: target?.credential ? String(target.credential.id) : null,
    port: typeof o.port === 'number' ? o.port : DEFAULT_SMB_PORT,
    encrypt: o.encrypt === true,
    is_active: target?.is_active ?? true,
  }
}

function optionsOf(v: TargetValues): Record<string, unknown> {
  return { port: typeof v.port === 'number' ? v.port : DEFAULT_SMB_PORT, encrypt: v.encrypt }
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
      address: (v) =>
        !v.trim()
          ? t('auth.required')
          : /^[\\/]{2}[^\\/\s]+[\\/]+[^\\/]+/.test(v.trim())
            ? null
            : t('connections.target.addressInvalid'),
      credential_id: (v) => (v ? null : t('auth.required')),
    },
    onValuesChange: () => test.reset(),
  })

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
          {...form.getInputProps('kind')}
        />
        <TextInput
          label={t('connections.target.address')}
          description={t('connections.target.addressHelp')}
          placeholder="\\servidor\recurso\carpeta"
          {...form.getInputProps('address')}
        />
        <Select
          label={t('connections.connection.credential')}
          description={t('connections.target.credentialHelp')}
          data={(credentials.data ?? []).map((c) => ({
            value: String(c.id),
            label: `${c.name} (${c.username})`,
          }))}
          searchable
          {...form.getInputProps('credential_id')}
        />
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
        <Switch
          label={t('connections.connection.active')}
          description={t('connections.target.activeHelp')}
          {...form.getInputProps('is_active', { type: 'checkbox' })}
        />
        <TestResultAlert result={test.data} subject="target" />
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
