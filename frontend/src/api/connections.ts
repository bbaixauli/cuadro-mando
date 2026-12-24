import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from './client'
import type { components } from './schema'

export type Server = components['schemas']['ServerOut']
export type ServerCreate = components['schemas']['ServerCreate']
export type ServerUpdate = components['schemas']['ServerUpdate']
export type ServerEngine = components['schemas']['ServerEngine']
export type TlsMode = components['schemas']['TlsMode']
export type Credential = components['schemas']['CredentialOut']
export type CredentialCreate = components['schemas']['CredentialCreate']
export type CredentialUpdate = components['schemas']['CredentialUpdate']
export type CredentialKind = components['schemas']['CredentialKind']
export type Connection = components['schemas']['ConnectionOut']
export type ConnectionCreate = components['schemas']['ConnectionCreate']
export type ConnectionUpdate = components['schemas']['ConnectionUpdate']
export type ConnectionTest = components['schemas']['ConnectionTest']
export type ConnectionTestResult = components['schemas']['ConnectionTestResult']
export type ServerTest = components['schemas']['ServerTest']
export type ServerTestResult = components['schemas']['ServerTestResult']
export type DiagnosisStep = components['schemas']['StepOut']
export type RestAuth = components['schemas']['RestAuth']
export const REST_AUTHS: RestAuth[] = ['none', 'basic', 'bearer', 'api_key', 'oauth2']
export type DeliveryTarget = components['schemas']['TargetOut']
export type DeliveryTargetIn = components['schemas']['TargetIn']
export type DeliveryTargetTest = components['schemas']['TargetTest']
export type DeliveryTargetSummary = components['schemas']['TargetSummary']
export type TargetKind = components['schemas']['DeliveryKind']

/** Tipos de destino disponibles (REST llegará más adelante). */
export const TARGET_KINDS = ['smb', 'ftp', 'sftp', 'rest'] as const satisfies readonly TargetKind[]
export type FileTargetKind = (typeof TARGET_KINDS)[number]
export const DEFAULT_TARGET_PORTS = { smb: 445, ftp: 21, sftp: 22 } as const

export const ENGINES: ServerEngine[] = ['postgresql', 'oracle', 'mysql', 'rest']
export const TLS_MODES: TlsMode[] = ['disable', 'verify', 'require']
export const DEFAULT_PORTS: Record<ServerEngine, number> = {
  postgresql: 5432,
  oracle: 1521,
  mysql: 3306,
  rest: 443,
}

/** Servidores, credenciales y conexiones se muestran juntos (contadores de uso): se invalidan a la vez. */
const key = ['connections'] as const

function useInvalidate() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: key })
}

export function useServers() {
  return useQuery({
    queryKey: [...key, 'servers'],
    queryFn: async () => unwrap(await api.GET('/api/v1/db-servers')),
  })
}

export function useCredentials() {
  return useQuery({
    queryKey: [...key, 'credentials'],
    queryFn: async () => unwrap(await api.GET('/api/v1/db-credentials')),
  })
}

export function useConnections() {
  return useQuery({
    queryKey: [...key, 'list'],
    queryFn: async () => unwrap(await api.GET('/api/v1/connections')),
  })
}

export function useTargets() {
  return useQuery({
    queryKey: [...key, 'targets'],
    queryFn: async () => unwrap(await api.GET('/api/v1/delivery-targets')),
  })
}

/** Destinos activos, para elegir uno en un envío (pide «Programar envíos»). */
export function useAvailableTargets(enabled = true) {
  return useQuery({
    queryKey: [...key, 'targets', 'available'],
    queryFn: async () => unwrap(await api.GET('/api/v1/delivery-targets/available')),
    enabled,
  })
}

export function useSaveTarget() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async ({ id, body }: { id?: number; body: DeliveryTargetIn }) =>
      id === undefined
        ? unwrap(await api.POST('/api/v1/delivery-targets', { body }))
        : unwrap(
            await api.PUT('/api/v1/delivery-targets/{target_id}', {
              params: { path: { target_id: id } },
              body,
            }),
          ),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

/** Prueba un destino guardado (id) o los datos del formulario: DNS, TCP, sesión y escritura. */
export function useTestTarget() {
  return useMutation({
    mutationFn: async (target: number | DeliveryTargetTest) =>
      typeof target === 'number'
        ? unwrap(
            await api.POST('/api/v1/delivery-targets/{target_id}/test', {
              params: { path: { target_id: target } },
            }),
          )
        : unwrap(await api.POST('/api/v1/delivery-targets/test', { body: target })),
    meta: { silent: true },
  })
}

export function useSaveServer() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async ({ id, body }: { id?: number; body: ServerCreate | ServerUpdate }) =>
      id === undefined
        ? unwrap(await api.POST('/api/v1/db-servers', { body: body as ServerCreate }))
        : unwrap(
            await api.PATCH('/api/v1/db-servers/{server_id}', {
              params: { path: { server_id: id } },
              body,
            }),
          ),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useSaveCredential() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async (
      save: { id?: undefined; body: CredentialCreate } | { id: number; body: CredentialUpdate },
    ) =>
      save.id === undefined
        ? unwrap(await api.POST('/api/v1/db-credentials', { body: save.body }))
        : unwrap(
            await api.PATCH('/api/v1/db-credentials/{credential_id}', {
              params: { path: { credential_id: save.id } },
              body: save.body,
            }),
          ),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export function useSaveConnection() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async ({ id, body }: { id?: number; body: ConnectionCreate | ConnectionUpdate }) =>
      id === undefined
        ? unwrap(await api.POST('/api/v1/connections', { body: body as ConnectionCreate }))
        : unwrap(
            await api.PATCH('/api/v1/connections/{connection_id}', {
              params: { path: { connection_id: id } },
              body,
            }),
          ),
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

export type DeletableKind = 'server' | 'credential' | 'connection' | 'target'

export function useDelete() {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: async ({ kind, id }: { kind: DeletableKind; id: number }) => {
      if (kind === 'server') {
        unwrap(
          await api.DELETE('/api/v1/db-servers/{server_id}', {
            params: { path: { server_id: id } },
          }),
        )
      } else if (kind === 'target') {
        unwrap(
          await api.DELETE('/api/v1/delivery-targets/{target_id}', {
            params: { path: { target_id: id } },
          }),
        )
      } else if (kind === 'credential') {
        unwrap(
          await api.DELETE('/api/v1/db-credentials/{credential_id}', {
            params: { path: { credential_id: id } },
          }),
        )
      } else {
        unwrap(
          await api.DELETE('/api/v1/connections/{connection_id}', {
            params: { path: { connection_id: id } },
          }),
        )
      }
    },
    onSuccess: invalidate,
    meta: { silent: true },
  })
}

/** Prueba una conexión guardada (id) o una combinación sin guardar (servidor + credencial). */
export function useTestConnection() {
  return useMutation({
    mutationFn: async (target: number | ConnectionTest) =>
      typeof target === 'number'
        ? unwrap(
            await api.POST('/api/v1/connections/{connection_id}/test', {
              params: { path: { connection_id: target } },
            }),
          )
        : unwrap(await api.POST('/api/v1/connections/test', { body: target })),
    meta: { silent: true },
  })
}

/** Prueba un servidor guardado (id) o los datos del formulario sin guardar: DNS, TCP, TLS, motor. */
export function useTestServer() {
  return useMutation({
    mutationFn: async (target: number | ServerTest) =>
      typeof target === 'number'
        ? unwrap(
            await api.POST('/api/v1/db-servers/{server_id}/test', {
              params: { path: { server_id: target } },
            }),
          )
        : unwrap(await api.POST('/api/v1/db-servers/test', { body: target })),
    meta: { silent: true },
  })
}
