import { Alert, Button, Group } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../api/errors'
import { errorMessage } from '../app/errorMessage'
import { PolicyProblems } from './PasswordFields'

/** Error de un formulario: incumplimientos de la política de contraseñas o mensaje de la API. */
export function FormError({ error }: { error: unknown }) {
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

/** Botones Cancelar / Guardar al pie de un formulario. */
export function FormActions({ onCancel, loading }: { onCancel: () => void; loading: boolean }) {
  const { t } = useTranslation()
  return (
    <Group justify="flex-end">
      <Button variant="default" onClick={onCancel}>
        {t('common.cancel')}
      </Button>
      <Button type="submit" loading={loading}>
        {t('common.save')}
      </Button>
    </Group>
  )
}
