/**
 * Historial para deshacer y rehacer. Los cambios con la misma clave de grupo seguidos (escribir en
 * un campo, arrastrar) se funden en un solo paso.
 */

export interface History<T> {
  past: T[]
  present: T
  future: T[]
  /** Grupo del último cambio (null: el siguiente cambio abre un paso nuevo). */
  group: string | null
}

export const HISTORY_LIMIT = 100

export function initHistory<T>(present: T): History<T> {
  return { past: [], present, future: [], group: null }
}

export function push<T>(history: History<T>, next: T, group: string | null = null): History<T> {
  if (Object.is(next, history.present)) return history
  if (group !== null && group === history.group) {
    return { ...history, present: next, future: [] }
  }
  return {
    past: [...history.past, history.present].slice(-HISTORY_LIMIT),
    present: next,
    future: [],
    group,
  }
}

export function undo<T>(history: History<T>): History<T> {
  const previous = history.past.at(-1)
  if (previous === undefined) return history
  return {
    past: history.past.slice(0, -1),
    present: previous,
    future: [history.present, ...history.future],
    group: null,
  }
}

export function redo<T>(history: History<T>): History<T> {
  const [next, ...future] = history.future
  if (next === undefined) return history
  return { past: [...history.past, history.present], present: next, future, group: null }
}

/** Cierra el grupo actual: el siguiente cambio será un paso nuevo aunque tenga la misma clave. */
export function seal<T>(history: History<T>): History<T> {
  return history.group === null ? history : { ...history, group: null }
}
