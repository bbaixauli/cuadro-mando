import { AppShell, Burger, Group, NavLink, Text } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { useTranslation } from 'react-i18next'
import { NavLink as RouterNavLink, Outlet } from 'react-router'
import { ExportsWatcher } from './ExportsWatcher'
import { useCan } from '../api/auth'
import { useInfo } from '../api/queries'
import { navItems } from './nav'
import { UserMenu } from './UserMenu'
import { ViewAsBanner } from './ViewAsBanner'

export function AppLayout() {
  const { t } = useTranslation()
  const [opened, { toggle, close }] = useDisclosure()
  const can = useCan()
  const items = navItems.filter((item) => !item.permission || can(item.permission))
  const info = useInfo()

  return (
    <>
      {/* Primer elemento enfocable (WCAG 2.4.1): lleva el foco al contenido sin cambiar la URL. */}
      <a
        href="#contenido"
        className="cm-skip-link"
        onClick={(e) => {
          e.preventDefault()
          document.getElementById('contenido')?.focus()
        }}
      >
        {t('nav.skip')}
      </a>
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
              aria-expanded={opened}
            />
            {/* El nombre no es un encabezado: el único <h1> es el título de cada página. */}
            <Text fw={700} size="lg" component="span">
              {t('app.title')}
            </Text>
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
              className="cm-nav-link"
            />
          ))}
        </AppShell.Navbar>

        <AppShell.Main id="contenido" tabIndex={-1} className="cm-main">
          <ViewAsBanner />
          <Outlet />
          <ExportsWatcher />
          <Group component="footer" className="cm-footer" gap="md" mt="xl" pt="sm">
            <Text size="sm" c="dimmed">
              {info.data
                ? t('footer.version', { app: t('app.title'), version: info.data.version })
                : t('app.title')}
            </Text>
          </Group>
        </AppShell.Main>
      </AppShell>
    </>
  )
}
