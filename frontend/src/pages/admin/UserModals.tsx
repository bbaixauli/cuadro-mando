import {
  Alert,
  Button,
  Checkbox,
  Group,
  Modal,
  PasswordInput,
  Stack,
  TextInput,
} from '@mantine/core'
import { useForm } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import { useTranslation } from 'react-i18next'
import type { User } from '../../api/auth'
import { ApiError } from '../../api/errors'
import { useCreateUser, useSetUserPassword, useUpdateUser } from '../../api/users'
import { errorMessage } from '../../app/errorMessage'
import { PolicyProblems } from '../../components/PasswordFields'

function FormError({ error }: { error: unknown }) {
  const { t } = useTranslation()
  if (!error) return null
  if (error instanceof ApiError && error.code === 'password_policy') {
    return <PolicyProblems error={error} />
  }
  return (
    <Alert color="red" role="alert">
      {errorMessage(error, t)}
    </Alert>
  )
}

function Actions({ onCancel, loading }: { onCancel: () => void; loading: boolean }) {
  const { t } = useTranslation()
  return (
    <Group justify="flex-end">
      <Button variant="default" onClick={onCancel}>
        {t('users.cancel')}
      </Button>
      <Button type="submit" loading={loading}>
        {t('users.save')}
      </Button>
    </Group>
  )
}

export function CreateUserModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const create = useCreateUser()
  const form = useForm({
    initialValues: {
      username: '',
      display_name: '',
      email: '',
      password: '',
      is_superuser: false,
      must_change_password: true,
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
            { ...values, email: values.email.trim() || null },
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
          <Checkbox
            label={t('users.superuser')}
            {...form.getInputProps('is_superuser', { type: 'checkbox' })}
          />
          <Actions onCancel={close} loading={create.isPending} />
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
  const form = useForm({
    initialValues: {
      display_name: user.display_name,
      email: user.email ?? '',
      is_active: user.is_active,
      is_superuser: user.is_superuser,
    },
  })

  return (
    <form
      onSubmit={form.onSubmit((values) =>
        update.mutate(
          { id: user.id, ...values, email: values.email.trim() || null },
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
        <TextInput label={t('users.displayName')} {...form.getInputProps('display_name')} />
        <TextInput label={t('users.email')} type="email" {...form.getInputProps('email')} />
        <Checkbox
          label={t('users.active')}
          {...form.getInputProps('is_active', { type: 'checkbox' })}
        />
        <Checkbox
          label={t('users.superuser')}
          {...form.getInputProps('is_superuser', { type: 'checkbox' })}
        />
        <Actions onCancel={onClose} loading={update.isPending} />
      </Stack>
    </form>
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
            <Actions onCancel={close} loading={setPassword.isPending} />
          </Stack>
        </form>
      )}
    </Modal>
  )
}
