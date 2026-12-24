import { useEffect } from 'react'
import { useAppearance } from '../api/appearance'

/** «Página – Aplicación – Organización», sin las partes vacías (WCAG 2.4.2). */
export function formatDocumentTitle(...parts: (string | null | undefined)[]): string {
  return parts
    .map((p) => p?.trim())
    .filter(Boolean)
    .join(' – ')
}

/** Pone el título de la pestaña del navegador con el de la página. */
export function useDocumentTitle(page: string | null | undefined) {
  const { app_name: app, organization } = useAppearance()
  useEffect(() => {
    document.title = formatDocumentTitle(page, app, organization)
  }, [page, app, organization])
}
