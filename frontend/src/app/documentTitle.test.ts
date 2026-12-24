import { describe, expect, it } from 'vitest'
import { formatDocumentTitle } from './documentTitle'

describe('título de la pestaña', () => {
  it('une página, aplicación y organización sin partes vacías', () => {
    expect(formatDocumentTitle('Consultas', 'Cuadro de mando', 'Ayuntamiento')).toBe(
      'Consultas – Cuadro de mando – Ayuntamiento',
    )
    expect(formatDocumentTitle(undefined, 'Cuadro de mando', ' ')).toBe('Cuadro de mando')
  })
})
