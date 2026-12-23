import { Avatar, Group, Menu, Text, UnstyledButton } from '@mantine/core'
import { IconApi, IconDownload, IconKey, IconLogout } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { useLogout, useMe } from '../api/auth'

export function UserMenu() {
  const { t } = useTranslation()
  const me = useMe()
  const logout = useLogout()
  const navigate = useNavigate()
  const user = me.data?.user
  if (!user) return null

  return (
    <Menu position="bottom-end" withinPortal>
      <Menu.Target>
        <UnstyledButton aria-label={t('auth.userMenu')}>
          <Group gap="xs">
            <Avatar size="sm" radius="xl" color="blue">
              {user.display_name.slice(0, 1).toUpperCase()}
            </Avatar>
            <Text size="sm" visibleFrom="sm">
              {user.display_name}
            </Text>
          </Group>
        </UnstyledButton>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Label>{user.username}</Menu.Label>
        {user.auth_source === 'local' && (
          <Menu.Item
            leftSection={<IconKey size={16} />}
            onClick={() => navigate('/cambiar-password')}
          >
            {t('auth.changePassword')}
          </Menu.Item>
        )}
        <Menu.Item
          leftSection={<IconDownload size={16} />}
          onClick={() => navigate('/exportaciones')}
        >
          {t('downloads.title')}
        </Menu.Item>
        <Menu.Item leftSection={<IconApi size={16} />} onClick={() => navigate('/tokens')}>
          {t('tokens.title')}
        </Menu.Item>
        <Menu.Item
          leftSection={<IconLogout size={16} />}
          onClick={() => logout.mutate(undefined, { onSettled: () => navigate('/login') })}
        >
          {t('auth.logout')}
        </Menu.Item>
      </Menu.Dropdown>
    </Menu>
  )
}
