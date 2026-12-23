import {
  Checkbox,
  Modal,
  MultiSelect,
  PasswordInput,
  Stack,
  Text,
  TextInput,
  Textarea,
  type MultiSelectProps,
} from '@mantine/core'
import { useForm } from '@mantine/form'
import { formatAttributes, parseAttributes } from './attributes'
import { notifications } from '@mantine/notifications'
import { useTranslation } from 'react-i18next'
import { type User, useMe } from '../../api/auth'
import { useRoles } from '../../api/roles'
import {
  useCreateServiceAccount,
  useCreateUser,
  useSetUserPassword,
  useUpdateUser,
} from '../../api/users'
import { TokensPanel } from '../../components/TokensPanel'
import { FormActions, FormError } from '../../components/FormParts'

function useIsSuperuser() {
  return useMe().data?.user.is_superuser ?? false
}

/** Selector de roles; los valores son los ids como texto. */
function RolesSelect(props: Omit<MultiSelectProps, 'data'>) {
  const { t } = useTranslation()
  const roles = useRoles()
  return (
    <MultiSelect
      label={t('users.roles')}
      placeholder={props.value?.length ? undefined : t('users.noRoles')}
      data={roles.data?.map((r) => ({ value: String(r.id), label: r.name })) ?? []}
      searchable
      clearable
      {...props}
    />
  )
}

export function CreateUserModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const create = useCreateUser()
  const isSuperuser = useIsSuperuser()
  const form = useForm({
    initialValues: {
      username: '',
      display_name: '',
      email: '',
      password: '',
      is_superuser: false,
      must_change_password: true,
      role_ids: [] as string[],
    },
    validate: {
      username: (v) => (v.trim() ? null : t('auth.required')),
      display_name: (v) => (v.trim() ? null : t('auth.required')),
      password: (v) => (v ? null : t('auth.required')),
    },
  })
  const close = () => {
    form.reset()
    create.reset()
    onClose()
  }

  return (
    <Modal opened={opened} onClose={close} title={t('users.create')}>
      <form
        onSubmit={form.onSubmit((values) =>
          create.mutate(
            {
              ...values,
              email: values.email.trim() || null,
              role_ids: values.role_ids.map(Number),
            },
            {
              onSuccess: () => {
                notifications.show({ color: 'green', message: t('users.created') })
                close()
              },
            },
          ),
        )}
      >
        <Stack>
          <FormError error={create.error} />
          <TextInput label={t('users.username')} {...form.getInputProps('username')} />
          <TextInput label={t('users.displayName')} {...form.getInputProps('display_name')} />
          <TextInput label={t('users.email')} type="email" {...form.getInputProps('email')} />
          <PasswordInput
            label={t('users.initialPassword')}
            autoComplete="new-password"
            {...form.getInputProps('password')}
          />
          <Checkbox
            label={t('users.mustChange')}
            {...form.getInputProps('must_change_password', { type: 'checkbox' })}
          />
          <RolesSelect {...form.getInputProps('role_ids')} />
          {isSuperuser && (
            <Checkbox
              label={t('users.superuser')}
              {...form.getInputProps('is_superuser', { type: 'checkbox' })}
            />
          )}
          <FormActions onCancel={close} loading={create.isPending} />
        </Stack>
      </form>
    </Modal>
  )
}

export function EditUserModal({ user, onClose }: { user: User | null; onClose: () => void }) {
  const { t } = useTranslation()
  return (
    <Modal opened={user !== null} onClose={onClose} title={t('users.edit')}>
      {/* key: formulario nuevo (valores y estado de la mutación) para cada usuario */}
      {user && <EditUserForm key={user.id} user={user} onClose={onClose} />}
    </Modal>
  )
}

function EditUserForm({ user, onClose }: { user: User; onClose: () => void }) {
  const { t } = useTranslation()
  const update = useUpdateUser()
  const isSuperuser = useIsSuperuser()
  const isLdap = user.auth_source === 'ldap'
  const form = useForm({
    initialValues: {
      display_name: user.display_name,
      email: user.email ?? '',
      is_active: user.is_active,
      is_superuser: user.is_superuser,
      role_ids: user.roles.map((r) => String(r.id)),
      attributes: formatAttributes(user.attributes),
    },
  })

  return (
    <form
      onSubmit={form.onSubmit((values) =>
        update.mutate(
          {
            id: user.id,
            ...(isLdap
              ? {}
              : {
                  display_name: values.display_name,
                  email: values.email.trim() || null,
                  attributes: parseAttributes(values.attributes),
                }),
            is_active: values.is_active,
            role_ids: values.role_ids.map(Number),
            // Solo un superusuario puede cambiarlo; el backend rechaza el campo de otros usuarios.
            ...(isSuperuser ? { is_superuser: values.is_superuser } : {}),
          },
          {
            onSuccess: () => {
              notifications.show({ color: 'green', message: t('users.updated') })
              onClose()
            },
          },
        ),
      )}
    >
      <Stack>
        <FormError error={update.error} />
        <TextInput label={t('users.username')} value={user.username} disabled />
        {/* Los datos de los usuarios LDAP se sobrescriben con los del directorio en cada acceso */}
        <TextInput
          label={t('users.displayName')}
          disabled={isLdap}
          description={isLdap ? t('users.syncedFromLdap') : undefined}
          {...form.getInputProps('display_name')}
        />
        <TextInput
          label={t('users.email')}
          type="email"
          disabled={isLdap}
          {...form.getInputProps('email')}
        />
        {isLdap ? (
          <LdapAttributes user={user} />
        ) : (
          <Textarea
            label={t('users.attributes')}
            description={t('users.attributesHelp')}
            placeholder="provincia=Valencia, Alicante"
            autosize
            minRows={2}
            {...form.getInputProps('attributes')}
          />
        )}
        <Checkbox
          label={t('users.active')}
          {...form.getInputProps('is_active', { type: 'checkbox' })}
        />
        <RolesSelect {...form.getInputProps('role_ids')} />
        {isSuperuser && (
          <Checkbox
            label={t('users.superuser')}
            {...form.getInputProps('is_superuser', { type: 'checkbox' })}
          />
        )}
        <FormActions onCancel={onClose} loading={update.isPending} />
      </Stack>
    </form>
  )
}

/** Atributos sincronizados del directorio (solo lectura). */
function LdapAttributes({ user }: { user: User }) {
  const { t } = useTranslation()
  const entries = Object.entries(user.attributes ?? {})
  return (
    <Stack gap={4}>
      <Text size="sm" fw={500}>
        {t('users.ldapAttributes')}
      </Text>
      {entries.length === 0 ? (
        <Text size="sm" c="dimmed">
          {t('users.noLdapAttributes')}
        </Text>
      ) : (
        entries.map(([name, values]) => (
          <Text key={name} size="sm">
            <Text span c="dimmed">
              {name}:
            </Text>{' '}
            {values.join(', ') || '—'}
          </Text>
        ))
      )}
      {user.synced_at && (
        <Text size="xs" c="dimmed">
          {t('users.syncedAt', { date: new Date(user.synced_at).toLocaleString('es-ES') })}
        </Text>
      )}
    </Stack>
  )
}

export function SetPasswordModal({ user, onClose }: { user: User | null; onClose: () => void }) {
  const { t } = useTranslation()
  const setPassword = useSetUserPassword()
  const form = useForm({ initialValues: { password: '', must_change_password: true } })
  const close = () => {
    form.reset()
    setPassword.reset()
    onClose()
  }

  return (
    <Modal
      opened={user !== null}
      onClose={close}
      title={user ? `${t('users.setPassword')}: ${user.username}` : ''}
    >
      {user && (
        <form
          onSubmit={form.onSubmit((values) =>
            setPassword.mutate(
              { id: user.id, ...values },
              {
                onSuccess: () => {
                  notifications.show({ color: 'green', message: t('users.passwordSet') })
                  close()
                },
              },
            ),
          )}
        >
          <Stack>
            <FormError error={setPassword.error} />
            <PasswordInput
              label={t('auth.newPassword')}
              autoComplete="new-password"
              {...form.getInputProps('password')}
            />
            <Checkbox
              label={t('users.mustChange')}
              {...form.getInputProps('must_change_password', { type: 'checkbox' })}
            />
            <FormActions onCancel={close} loading={setPassword.isPending} />
          </Stack>
        </form>
      )}
    </Modal>
  )
}

export function CreateServiceAccountModal({
  opened,
  onClose,
}: {
  opened: boolean
  onClose: () => void
}) {
  const { t } = useTranslation()
  const create = useCreateServiceAccount()
  const form = useForm({
    initialValues: { username: '', display_name: '', email: '', role_ids: [] as string[] },
    validate: {
      username: (v) => (v.trim() ? null : t('auth.required')),
      display_name: (v) => (v.trim() ? null : t('auth.required')),
    },
  })
  const close = () => {
    form.reset()
    create.reset()
    onClose()
  }

  return (
    <Modal opened={opened} onClose={close} title={t('users.createService')}>
      <form
        onSubmit={form.onSubmit((values) =>
          create.mutate(
            {
              ...values,
              email: values.email.trim() || null,
              role_ids: values.role_ids.map(Number),
            },
            {
              onSuccess: () => {
                notifications.show({ color: 'green', message: t('users.serviceCreated') })
                close()
              },
            },
          ),
        )}
      >
        <Stack>
          <Text size="sm" c="dimmed">
            {t('users.serviceHelp')}
          </Text>
          <FormError error={create.error} />
          <TextInput label={t('users.username')} {...form.getInputProps('username')} />
          <TextInput label={t('users.displayName')} {...form.getInputProps('display_name')} />
          <TextInput label={t('users.email')} type="email" {...form.getInputProps('email')} />
          <RolesSelect {...form.getInputProps('role_ids')} />
          <FormActions onCancel={close} loading={create.isPending} />
        </Stack>
      </form>
    </Modal>
  )
}

/** Tokens de API de un usuario (alta solo para cuentas de servicio). */
export function UserTokensModal({ user, onClose }: { user: User | null; onClose: () => void }) {
  const { t } = useTranslation()
  return (
    <Modal
      opened={user !== null}
      onClose={onClose}
      title={user ? `${t('tokens.title')}: ${user.username}` : ''}
      size="xl"
    >
      {user && <TokensPanel key={user.id} owner={user.id} />}
    </Modal>
  )
}
