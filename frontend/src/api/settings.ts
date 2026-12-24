import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type SettingsGroupName = components['schemas']['SettingsGroup']
export type SettingsGroup = components['schemas']['SettingsGroupOut']
export type Setting = components['schemas']['SettingOut']
export type FieldSpec = components['schemas']['FieldSpec']
export type SettingsChanges = components['schemas']['SettingsUpdate']
export type ServerModels = components['schemas']['ServerModelsOut']
export type ServerModel = components['schemas']['ModelOut']

const settingsKey = ['settings'] as const

/** Configuración editable (Administración → Configuración, #98). */
export function useSettingsQuery() {
  return useQuery({
    queryKey: settingsKey,
    queryFn: async () => unwrap(await api.GET('/api/v1/settings')),
  })
}

function useApplied() {
  const client = useQueryClient()
  return (group: SettingsGroup) => {
    client.setQueryData<SettingsGroup[]>(settingsKey, (groups) =>
      groups?.map((g) => (g.group === group.group ? group : g)),
    )
    // LDAP y LLM cambian lo que muestra el resto de la aplicación (login, funciones con LLM).
    if (group.group === 'ldap') void client.invalidateQueries({ queryKey: ['info'] })
    if (group.group === 'llm') void client.invalidateQueries({ queryKey: ['llm'] })
  }
}

export function useSaveSettings(group: SettingsGroupName) {
  const applied = useApplied()
  return useMutation({
    mutationFn: async (body: SettingsChanges & { force?: boolean }) =>
      unwrap(
        await api.PUT('/api/v1/settings/{group}', {
          params: { path: { group } },
          body: { force: false, ...body },
        }),
      ),
    onSuccess: applied,
    meta: { silent: true },
  })
}

export function useResetSettings(group: SettingsGroupName) {
  const applied = useApplied()
  return useMutation({
    mutationFn: async () =>
      unwrap(await api.DELETE('/api/v1/settings/{group}', { params: { path: { group } } })),
    onSuccess: applied,
    meta: { silent: true },
  })
}

/** «Probar con estos valores» de LDAP: la configuración del formulario, sin guardarla. */
export function useTestLdapDraft() {
  return useMutation({
    mutationFn: async (body: components['schemas']['LdapDraftTest']) =>
      unwrap(await api.POST('/api/v1/settings/ldap/test', { body })),
    meta: { silent: true },
  })
}

export function useTestLlmDraft() {
  return useMutation({
    mutationFn: async (body: SettingsChanges) =>
      unwrap(await api.POST('/api/v1/settings/llm/test', { body })),
    meta: { silent: true },
  })
}

/** «Probar con estos valores» del correo; con `to`, envía un correo de prueba. */
export function useTestMailDraft() {
  return useMutation({
    mutationFn: async (body: components['schemas']['MailDraftTest']) =>
      unwrap(await api.POST('/api/v1/settings/mail/test', { body })),
    meta: { silent: true },
  })
}

/** Modelos del servidor LLM con los valores del formulario (la clave no pasa por el navegador). */
export function useServerModels() {
  return useMutation({
    mutationFn: async (body: SettingsChanges) =>
      unwrap(await api.POST('/api/v1/settings/llm/models', { body })),
    meta: { silent: true },
  })
}
