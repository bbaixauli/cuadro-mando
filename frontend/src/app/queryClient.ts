import { notifications } from '@mantine/notifications'
import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query'
import i18n from '../i18n'
import { ApiError } from '../api/errors'
import { errorMessage } from './errorMessage'

function notifyError(error: unknown) {
  notifications.show({
    color: 'red',
    title: i18n.t('errors.title'),
    message: errorMessage(error, i18n.t),
  })
}

declare module '@tanstack/react-query' {
  interface Register {
    queryMeta: { silent?: boolean }
    mutationMeta: { silent?: boolean }
  }
}

/**
 * Sesión caducada o cambio de contraseña pendiente: se actualiza el usuario actual para que las
 * rutas protegidas redirijan (login o cambio de contraseña). Devuelve si el error era de este tipo.
 */
function handleSessionError(client: QueryClient, error: unknown): boolean {
  if (!(error instanceof ApiError)) return false
  if (error.status === 401 && error.code === 'not_authenticated') {
    client.setQueryData(['me'], null)
    return true
  }
  if (error.code === 'password_change_required') {
    void client.invalidateQueries({ queryKey: ['me'] })
    return true
  }
  return false
}

/** Cliente de TanStack Query: notifica los errores salvo que la consulta use `meta.silent`. */
export function createQueryClient() {
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => {
        if (handleSessionError(client, error)) return
        if (!query.meta?.silent) notifyError(error)
      },
    }),
    mutationCache: new MutationCache({
      onError: (error, _vars, _ctx, mutation) => {
        if (handleSessionError(client, error)) return
        if (!mutation.meta?.silent) notifyError(error)
      },
    }),
    defaultOptions: {
      queries: {
        // Sin reintentos para errores 4xx: no se van a resolver solos.
        retry: (failureCount, error) =>
          !(error instanceof ApiError && error.status < 500) && failureCount < 2,
        refetchOnWindowFocus: false,
      },
    },
  })
  return client
}
