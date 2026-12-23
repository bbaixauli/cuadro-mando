import { Anchor } from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { exportFileUrl, isPending, pendingExportsKey, useExports } from '../api/exports'

/**
 * Sigue las exportaciones asíncronas pedidas en esta sesión y avisa cuando terminan, con el
 * enlace para descargarlas. Solo consulta la API mientras hay alguna pendiente.
 */
export function ExportsWatcher() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const pending = useQuery<number[]>({
    queryKey: pendingExportsKey,
    queryFn: () => [],
    initialData: [],
    staleTime: Infinity,
  }).data
  const exports = useExports({ enabled: pending.length > 0, poll: pending.length > 0 })

  useEffect(() => {
    if (!exports.data || pending.length === 0) return
    const done = exports.data.filter((e) => pending.includes(e.id) && !isPending(e))
    if (done.length === 0) return
    for (const e of done) {
      notifications.show(
        e.status === 'success'
          ? {
              color: 'green',
              autoClose: false,
              title: t('downloads.readyTitle'),
              message: (
                <Anchor href={exportFileUrl(e.id)} download={e.file_name}>
                  {t('downloads.ready', { name: e.file_name })}
                </Anchor>
              ),
            }
          : {
              color: 'red',
              title: t('downloads.failedTitle'),
              message: e.error ?? e.file_name,
            },
      )
    }
    const finished = new Set(done.map((e) => e.id))
    queryClient.setQueryData<number[]>(pendingExportsKey, (old = []) =>
      old.filter((id) => !finished.has(id)),
    )
  }, [exports.data, pending, queryClient, t])

  return null
}
