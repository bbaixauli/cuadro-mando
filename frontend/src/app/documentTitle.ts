import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'

/** «Página – Aplicación – Organización», sin las partes vacías (WCAG 2.4.2). */
export function formatDocumentTitle(...parts: (string | null | undefined)[]): string {
  return parts
    .map((p) => p?.trim())
    .filter(Boolean)
    .join(' – ')
}

/** Pone el título de la pestaña del navegador con el de la página. */
export function useDocumentTitle(page: string | null | undefined) {
  const { t } = useTranslation()
  const app = t('app.title')
  useEffect(() => {
    document.title = formatDocumentTitle(page, app)
  }, [page, app])
}
