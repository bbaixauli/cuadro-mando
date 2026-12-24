import { Alert, Button, Center, Paper, PasswordInput, Stack, Text, TextInput } from '@mantine/core'
import { useForm } from '@mantine/form'
import { useTranslation } from 'react-i18next'
import { Navigate, useSearchParams } from 'react-router'
import { useLogin, useMe } from '../api/auth'
import { errorMessage } from '../app/errorMessage'
import { PageTitle } from '../components/PageTitle'
import { BrandMark } from '../app/Brand'
import { useAppearance } from '../api/appearance'

/** Solo rutas internas como destino tras el login (evita redirecciones abiertas). */
function safeNext(next: string | null): string {
  return next && next.startsWith('/') && !next.startsWith('//') ? next : '/'
}

export function LoginPage() {
  const { t } = useTranslation()
  const me = useMe()
  const login = useLogin()
  const appearance = useAppearance()
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const form = useForm({
    initialValues: { username: '', password: '' },
    validate: {
      username: (v) => (v.trim() ? null : t('auth.required')),
      password: (v) => (v ? null : t('auth.required')),
    },
  })

  if (me.data) return <Navigate to={next} replace />

  return (
    <Center component="main" mih="100vh" p="md">
      <Paper withBorder shadow="sm" p="xl" w={380}>
        <form
          // Al iniciar sesión se rellena el usuario actual y el <Navigate> de arriba redirige.
          onSubmit={form.onSubmit((values) => login.mutate(values))}
        >
          <Stack>
            <BrandMark size="xl" />
            <PageTitle size="h4">{t('auth.loginTitle')}</PageTitle>
            {login.error && (
              <Alert color="red" role="alert">
                {errorMessage(login.error, t)}
              </Alert>
            )}
            <TextInput
              label={t('auth.username')}
              autoComplete="username"
              {...form.getInputProps('username')}
            />
            <PasswordInput
              label={t('auth.password')}
              autoComplete="current-password"
              {...form.getInputProps('password')}
            />
            <Button type="submit" loading={login.isPending}>
              {t('auth.login')}
            </Button>
            {/* Aviso de uso (manual de estilos 6.1). */}
            {appearance.login_notice && (
              <Text size="sm" c="dimmed">
                {appearance.login_notice}
              </Text>
            )}
          </Stack>
        </form>
      </Paper>
    </Center>
  )
}
