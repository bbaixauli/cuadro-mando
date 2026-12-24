import { MantineProvider } from '@mantine/core'
import { Notifications } from '@mantine/notifications'
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query'
import { type ReactNode, useEffect, useMemo } from 'react'
import { I18nextProvider } from 'react-i18next'
import { imageUrl, useAppearance } from '../api/appearance'
import i18n from '../i18n'
import { buildCssVariablesResolver, buildTheme } from './theme'

/** Tema, modo de color y favicon según la apariencia configurada. */
function Themed({ children, env }: { children: ReactNode; env: 'default' | 'test' }) {
  const appearance = useAppearance()
  const theme = useMemo(() => buildTheme(appearance), [appearance])
  const resolver = useMemo(() => buildCssVariablesResolver(appearance), [appearance])
  const favicon = imageUrl(appearance, 'favicon')

  useEffect(() => {
    const link = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
    if (!link) return
    link.href = favicon ?? '/favicon.svg'
    link.type = favicon ? '' : 'image/svg+xml'
  }, [favicon])

  return (
    <MantineProvider
      theme={theme}
      cssVariablesResolver={resolver}
      defaultColorScheme="auto"
      forceColorScheme={appearance.color_scheme === 'light' ? 'light' : undefined}
      env={env}
    >
      {/* Al menos 6 s en pantalla (manual de estilos 4.6, WCAG 2.2.1). */}
      <Notifications position="top-right" autoClose={6000} />
      {children}
    </MantineProvider>
  )
}

export function Providers({
  queryClient,
  children,
  env = 'default',
}: {
  queryClient: QueryClient
  children: ReactNode
  /** `test`: Mantine sin transiciones ni portales (pruebas con jsdom). */
  env?: 'default' | 'test'
}) {
  return (
    <I18nextProvider i18n={i18n}>
      <QueryClientProvider client={queryClient}>
        <Themed env={env}>{children}</Themed>
      </QueryClientProvider>
    </I18nextProvider>
  )
}
