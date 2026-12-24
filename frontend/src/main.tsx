import '@mantine/core/styles.css'
import '@mantine/notifications/styles.css'
import './app/global.css'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router'
import { Providers } from './app/Providers'
import { createQueryClient } from './app/queryClient'
import { routes } from './app/routes'

const root = document.getElementById('root')
if (!root) throw new Error('No se encuentra el elemento #root')

const router = createBrowserRouter(routes)
const queryClient = createQueryClient()

createRoot(root).render(
  <StrictMode>
    <Providers queryClient={queryClient}>
      <RouterProvider router={router} />
    </Providers>
  </StrictMode>,
)
