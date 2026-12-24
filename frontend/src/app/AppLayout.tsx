import { AppShell, Burger, Group, NavLink, Text } from '@mantine/core'
import { useAppearance } from '../api/appearance'
import { AppFooter, BrandMark } from './Brand'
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
  const appearance = useAppearance()
  const onBrand = appearance.header === 'brand'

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
        <AppShell.Header className="cm-header" data-brand={onBrand || undefined}>
          <Group h="100%" px="md" gap="sm">
            <Burger
              opened={opened}
              onClick={toggle}
              hiddenFrom="sm"
              size="sm"
              aria-label={t('nav.toggle')}
              aria-expanded={opened}
            />
            <BrandMark onBrand={onBrand} />
            {appearance.subtitle && (
              <Text size="sm" c={onBrand ? 'inherit' : 'dimmed'} visibleFrom="md">
                {appearance.subtitle}
              </Text>
            )}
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
          <AppFooter />
        </AppShell.Main>
      </AppShell>
    </>
  )
}
