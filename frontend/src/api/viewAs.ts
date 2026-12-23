import { useSyncExternalStore } from 'react'
import { api, unwrap } from './client'
import type { components } from './schema'

export type ViewAs = components['schemas']['ViewAsResponse']

/** «Ver como usuario»: el usuario que el administrador está viendo, guardado en la pestaña. */
const STORAGE_KEY = 'cm_view_as'
export const VIEW_AS_HEADER = 'X-View-As'
const listeners = new Set<() => void>()
let cached: { raw: string | null; value: ViewAs | null } = { raw: null, value: null }

export function getViewAs(): ViewAs | null {
  const raw = sessionStorage.getItem(STORAGE_KEY)
  if (raw !== cached.raw) {
    let value: ViewAs | null = null
    try {
      value = raw ? (JSON.parse(raw) as ViewAs) : null
    } catch {
      value = null
    }
    cached = { raw, value }
  }
  return cached.value
}

function emit() {
  for (const listener of listeners) listener()
}

export async function startViewAs(userId: number): Promise<ViewAs> {
  const data = unwrap(await api.POST('/api/v1/auth/view-as', { body: { user_id: userId } }))
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(data))
  emit()
  return data
}

export function stopViewAs() {
  sessionStorage.removeItem(STORAGE_KEY)
  emit()
}

export function useViewAs(): ViewAs | null {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    getViewAs,
    () => null,
  )
}
