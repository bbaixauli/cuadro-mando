import { List, PasswordInput } from '@mantine/core'
import type { UseFormReturnType } from '@mantine/form'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../api/errors'

/** Campos de contraseña nueva + confirmación. */
export function NewPasswordFields<T extends { new_password: string; confirm: string }>({
  form,
}: {
  form: UseFormReturnType<T>
}) {
  const { t } = useTranslation()
  return (
    <>
      <PasswordInput
        label={t('auth.newPassword')}
        autoComplete="new-password"
        {...form.getInputProps('new_password')}
      />
      <PasswordInput
        label={t('auth.confirmPassword')}
        autoComplete="new-password"
        {...form.getInputProps('confirm')}
      />
    </>
  )
}

/** Incumplimientos de la política de contraseñas devueltos por la API, si los hay. */
export function PolicyProblems({ error }: { error: unknown }) {
  if (!(error instanceof ApiError) || error.code !== 'password_policy') return null
  const problems = Array.isArray(error.detail) ? (error.detail as string[]) : []
  return (
    <List size="sm" c="red">
      {problems.map((p) => (
        <List.Item key={p}>{p}</List.Item>
      ))}
    </List>
  )
}
