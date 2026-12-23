import { describe, expect, it } from 'vitest'
import { lineDiff, stableJson } from './lineDiff'

const kinds = (before: string, after: string) =>
  lineDiff(before, after).map(
    (l) => `${l.kind === 'same' ? ' ' : l.kind === 'add' ? '+' : '-'}${l.text}`,
  )

describe('lineDiff', () => {
  it('textos iguales: todo igual', () => {
    expect(kinds('a\nb', 'a\nb')).toEqual([' a', ' b'])
  })

  it('cambio de una línea en medio', () => {
    expect(kinds('SELECT a\nFROM t\nWHERE x > 1', 'SELECT a\nFROM t\nWHERE x >= 1')).toEqual([
      ' SELECT a',
      ' FROM t',
      '-WHERE x > 1',
      '+WHERE x >= 1',
    ])
  })

  it('líneas añadidas y borradas conservando las comunes', () => {
    expect(kinds('a\nb\nc\nd', 'a\nc\nd\ne')).toEqual([' a', '-b', ' c', ' d', '+e'])
  })

  it('desde o hacia texto vacío', () => {
    expect(kinds('', 'a\nb')).toEqual(['+a', '+b'])
    expect(kinds('a', '')).toEqual(['-a'])
  })

  it('normaliza los finales de línea de Windows', () => {
    expect(kinds('a\r\nb', 'a\nb')).toEqual([' a', ' b'])
  })
})

describe('stableJson', () => {
  it('ordena las claves y omite los nulos', () => {
    expect(stableJson([{ type: 'number', name: 'x', default: null }])).toBe(
      stableJson([{ name: 'x', type: 'number' }]),
    )
  })
})
