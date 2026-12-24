import { describe, expect, it } from 'vitest'
import { formatHeaders, parseHeaders } from './restHeaders'

describe('cabeceras de una fuente REST', () => {
  it('lee «Nombre: valor» por línea e ignora las vacías', () => {
    expect(parseHeaders('Accept: application/json\n\n X-Origen : cuadro: mando ')).toEqual({
      Accept: 'application/json',
      'X-Origen': 'cuadro: mando',
    })
  })

  it('escribe una cabecera por línea', () => {
    expect(formatHeaders({ A: '1', B: '2' })).toBe('A: 1\nB: 2')
    expect(formatHeaders(undefined)).toBe('')
  })
})
