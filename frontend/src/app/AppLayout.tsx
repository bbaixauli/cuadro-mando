import { AppShell, Burger, Group, NavLink, Text, Title } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { useTranslation } from 'react-i18next'
import { NavLink as RouterNavLink, Outlet } from 'react-router'
import { ExportsWatcher } from './ExportsWatcher'
import { useCan } from '../api/auth'
import { navItems } from './nav'
import { UserMenu } from './UserMenu'
import { ViewAsBanner } from './ViewAsBanner'

export function AppLayout() {
  const { t } = useTranslation()
  const [opened, { toggle, close }] = useDisclosure()
  const can = useCan()
  const items = navItems.filter((item) => !item.permission || can(item.permission))

  return (
    <AppShell
      header={{ height: 56 }}
      navbar={{ width: 240, breakpoint: 'sm', collapsed: { mobile: !opened } }}
      padding="md"
    >
      <AppShell.Header>
        <Group h="100%" px="md" gap="sm">
          <Burger
            opened={opened}
            onClick={toggle}
            hiddenFrom="sm"
            size="sm"
            aria-label={t('nav.toggle')}
          />
          <Title order={1} size="h4">
            {t('app.title')}
          </Title>
          <Text size="sm" c="dimmed" visibleFrom="md">
            {t('app.subtitle')}
          </Text>
          <Group ml="auto">
            <UserMenu />
          </Group>
        </Group>
      </AppShell.Header>

      <AppShell.Navbar p="xs" aria-label={t('nav.main')}>
        {items.map((item) => (
          <NavLink
            key={item.to}
            component={RouterNavLink}
            to={item.to}
            end={item.to === '/'}
            label={t(item.label)}
            leftSection={item.icon}
            onClick={close}
          />
        ))}
      </AppShell.Navbar>

      <AppShell.Main>
        <ViewAsBanner />
        <Outlet />
        <ExportsWatcher />
      </AppShell.Main>
    </AppShell>
  )
}
