import { MantineProvider } from '@mantine/core'
import { Notifications } from '@mantine/notifications'
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { I18nextProvider } from 'react-i18next'
import i18n from '../i18n'
import { cssVariablesResolver, theme } from './theme'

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
      <MantineProvider
        theme={theme}
        cssVariablesResolver={cssVariablesResolver}
        defaultColorScheme="auto"
        env={env}
      >
        {/* Al menos 6 s en pantalla (manual de estilos 4.6, WCAG 2.2.1). */}
        <Notifications position="top-right" autoClose={6000} />
        <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
      </MantineProvider>
    </I18nextProvider>
  )
}
