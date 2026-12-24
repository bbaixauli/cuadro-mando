import { describe, expect, it } from 'vitest'
import type { Setting } from '../../api/settings'
import {
  EMPTY_DRAFT,
  fieldErrors,
  formatValue,
  isDirty,
  resetField,
  sections,
  setValue,
  shownValue,
  undoField,
} from './settingsForm'

const setting = (name: string, value: unknown, extra: Partial<Setting> = {}): Setting => ({
  name,
  env_var: `CM_LDAP__${name.toUpperCase()}`,
  description: '',
  value,
  default: null,
  secret: false,
  is_set: null,
  source: 'admin',
  env_ignored: false,
  spec: { kind: 'string', nullable: true, multiline: false },
  ...extra,
})

describe('formulario de configuración', () => {
  it('un valor que vuelve a ser el efectivo deja de ser un cambio', () => {
    const group = setting('required_group', 'admins')
    const changed = setValue(EMPTY_DRAFT, group, 'otros')
    expect(changed.values).toEqual({ required_group: 'otros' })
    expect(isDirty(setValue(changed, group, 'admins'))).toBe(false)
  })

  it('restablecer muestra el valor por defecto y se puede deshacer', () => {
    const group = setting('required_group', 'admins')
    const reset = resetField(setValue(EMPTY_DRAFT, group, 'otros'), group.name)
    expect(reset).toEqual({ values: {}, reset: ['required_group'] })
    expect(shownValue(group, reset)).toBeNull()
    expect(isDirty(undoField(reset, group.name))).toBe(false)
  })

  it('un secreto siempre es un cambio (no se conoce su valor)', () => {
    const key = setting('bind_password', null, { secret: true, is_set: true })
    expect(setValue(EMPTY_DRAFT, key, null).values).toEqual({ bind_password: null })
  })

  it('reparte los campos de LDAP en apartados', () => {
    const fields = ['enabled', 'bind_dn', 'required_group', 'nuevo'].map((n) => setting(n, null))
    expect(sections('ldap', fields).map((s) => [s.key, s.fields.map((f) => f.name)])).toEqual([
      ['connection', ['enabled']],
      ['account', ['bind_dn']],
      ['access', ['required_group', 'nuevo']],
    ])
    expect(sections('auth', fields)).toEqual([{ key: null, fields }])
  })

  it('formatea valores y errores', () => {
    const words = { yes: 'sí', no: 'no', none: 'sin valor' }
    expect(formatValue(null, words)).toBe('sin valor')
    expect(formatValue(true, words)).toBe('sí')
    expect(formatValue(['a', 'b'], words)).toBe('a, b')
    expect(formatValue(120000, words)).toBe('120.000')
    expect(
      fieldErrors([
        { field: 'urls', message: 'Falta.' },
        { field: 'urls', message: 'Otra.' },
      ]),
    ).toEqual({ urls: 'Falta. Otra.' })
    expect(fieldErrors('no')).toEqual({})
  })
})
