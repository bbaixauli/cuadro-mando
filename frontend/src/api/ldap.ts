import { useMutation } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type LdapTest = components['schemas']['LdapTest']
export type LdapTestResult = components['schemas']['LdapTestResult']

/** Diagnóstico de LDAP por pasos; con usuario (y contraseña), también sus grupos y roles. */
export function useTestLdap() {
  return useMutation({
    mutationFn: async (body: LdapTest) => unwrap(await api.POST('/api/v1/ldap/test', { body })),
    meta: { silent: true },
  })
}
