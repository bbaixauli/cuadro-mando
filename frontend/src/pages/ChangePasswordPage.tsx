import { Alert, Button, Center, Paper, PasswordInput, Stack } from '@mantine/core'
import { useForm } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { useChangePassword, useMe } from '../api/auth'
import { ApiError } from '../api/errors'
import { errorMessage } from '../app/errorMessage'
import { NewPasswordFields, PolicyProblems } from '../components/PasswordFields'
import { PageTitle } from '../components/PageTitle'

export function ChangePasswordPage() {
  const { t } = useTranslation()
  const me = useMe()
  const change = useChangePassword()
  const navigate = useNavigate()
  const form = useForm({
    initialValues: { current_password: '', new_password: '', confirm: '' },
    validate: {
      current_password: (v) => (v ? null : t('auth.required')),
      new_password: (v) => (v ? null : t('auth.required')),
      confirm: (v, values) => (v === values.new_password ? null : t('auth.passwordsDontMatch')),
    },
  })
  const forced = me.data?.user.must_change_password

  return (
    <Center component={forced ? 'main' : 'div'} mih={forced ? '100vh' : undefined} p="md">
      <Paper withBorder shadow="sm" p="xl" w={420}>
        <form
          onSubmit={form.onSubmit(({ current_password, new_password }) =>
            change.mutate(
              { current_password, new_password },
              {
                onSuccess: () => {
                  notifications.show({ color: 'green', message: t('auth.passwordChanged') })
                  navigate('/', { replace: true })
                },
              },
            ),
          )}
        >
          <Stack>
            <PageTitle size="h3">{t('auth.changePasswordTitle')}</PageTitle>
            {forced && <Alert color="yellow">{t('auth.mustChange')}</Alert>}
            {change.error &&
              !(change.error instanceof ApiError && change.error.code === 'password_policy') && (
                <Alert color="red" role="alert">
                  {errorMessage(change.error, t)}
                </Alert>
              )}
            <PolicyProblems error={change.error} />
            <PasswordInput
              label={t('auth.currentPassword')}
              autoComplete="current-password"
              {...form.getInputProps('current_password')}
            />
            <NewPasswordFields form={form} />
            <Button type="submit" loading={change.isPending}>
              {t('auth.save')}
            </Button>
          </Stack>
        </form>
      </Paper>
    </Center>
  )
}
