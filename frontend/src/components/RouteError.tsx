import { Alert, Button, Stack } from '@mantine/core'
import { IconAlertTriangle } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import { useRouteError } from 'react-router'
import { errorMessage } from '../app/errorMessage'

/** Página de error para fallos al renderizar una ruta. */
export function RouteError() {
  const error = useRouteError()
  const { t } = useTranslation()

  return (
    <Stack p="xl" maw={640} mx="auto">
      <Alert color="red" title={t('errors.title')} icon={<IconAlertTriangle />}>
        {errorMessage(error, t)}
      </Alert>
      <Button variant="light" onClick={() => window.location.assign('/')}>
        {t('errors.backHome')}
      </Button>
    </Stack>
  )
}
