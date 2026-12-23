import { Alert, Button, Group, Text } from '@mantine/core'
import { IconEye } from '@tabler/icons-react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { stopViewAs, useViewAs } from '../api/viewAs'

/** Aviso permanente mientras un administrador ve la aplicación como otro usuario. */
export function ViewAsBanner() {
  const { t } = useTranslation()
  const viewAs = useViewAs()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  if (!viewAs) return null

  const exit = () => {
    stopViewAs()
    void queryClient.resetQueries()
    void navigate('/admin/usuarios')
  }

  return (
    <Alert color="yellow" icon={<IconEye size={18} />} mb="md" p="xs">
      <Group justify="space-between" gap="xs">
        <Text size="sm">
          {t('viewAs.banner', {
            name: viewAs.user.display_name,
            username: viewAs.user.username,
          })}
        </Text>
        <Button size="xs" variant="white" color="yellow" onClick={exit}>
          {t('viewAs.exit')}
        </Button>
      </Group>
    </Alert>
  )
}
