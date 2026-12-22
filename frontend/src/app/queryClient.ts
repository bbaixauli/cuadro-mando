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

/** Cliente de TanStack Query: notifica los errores salvo que la consulta use `meta.silent`. */
export function createQueryClient() {
  return new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => {
        if (!query.meta?.silent) notifyError(error)
      },
    }),
    mutationCache: new MutationCache({
      onError: (error, _vars, _ctx, mutation) => {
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
}
