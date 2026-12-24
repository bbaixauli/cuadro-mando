import type { Setting, SettingsChanges, SettingsGroupName } from '../../api/settings'

/** Cambios del formulario de un grupo: valores nuevos y campos que vuelven a su valor por defecto. */
export interface SettingsDraft {
  values: Record<string, unknown>
  reset: string[]
}

export const EMPTY_DRAFT: SettingsDraft = { values: {}, reset: [] }

/** Campos de modelo del LLM: selector con los modelos del servidor. */
export const LLM_MODEL_FIELDS = ['model', 'model_sql', 'model_dashboard', 'model_analysis']

/** Apartados de las pestañas largas; las demás van en uno solo. */
export const SECTIONS: Partial<Record<SettingsGroupName, Record<string, string[]>>> = {
  ldap: {
    connection: ['enabled', 'urls', 'start_tls', 'tls_verify', 'ca_pem', 'timeout_seconds'],
    account: [
      'bind_mode',
      'bind_dn',
      'bind_password',
      'user_dn_template',
      'user_search_base',
      'user_search_filter',
    ],
    attributes: ['display_name_attribute', 'email_attribute', 'extra_attributes'],
    groups: [
      'group_search_base',
      'group_filter',
      'group_member_attribute',
      'group_name_attribute',
      'nested_groups',
      'ad_matching_rule_in_chain',
    ],
    access: ['required_group', 'auto_create_users'],
  },
  llm: {
    server: ['enabled', 'base_url', 'api_key', 'proxy', 'tls_verify', 'ca_pem', 'timeout_seconds'],
    models: [...LLM_MODEL_FIELDS, 'max_tokens', 'temperature'],
    data: ['data_policy', 'sample_rows', 'component_rows', 'example_values', 'context_chars'],
  },
  mail: {
    server: ['enabled', 'host', 'port', 'security', 'tls_verify', 'ca_pem', 'timeout_seconds'],
    account: ['username', 'password', 'from_address', 'from_name'],
    limits: ['allowed_domains', 'max_attachment_mb', 'public_url', 'link_days'],
  },
}

/** Campos de cada apartado, en orden; los que no estén en ninguno, al final del último. */
export function sections(
  group: SettingsGroupName,
  fields: Setting[],
): { key: string | null; fields: Setting[] }[] {
  const layout = SECTIONS[group]
  if (!layout) return [{ key: null, fields }]
  const byName = new Map(fields.map((f) => [f.name, f]))
  const placed = new Set(Object.values(layout).flat())
  const result = Object.entries(layout).map(([key, names]) => ({
    key,
    fields: names.flatMap((n) => byName.get(n) ?? []),
  }))
  const rest = fields.filter((f) => !placed.has(f.name))
  result.at(-1)?.fields.push(...rest)
  return result.filter((s) => s.fields.length > 0)
}

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null)

/** Valor que muestra el formulario: el cambiado, el por defecto si se restablece o el efectivo. */
export function shownValue(setting: Setting, draft: SettingsDraft): unknown {
  if (setting.name in draft.values) return draft.values[setting.name]
  if (draft.reset.includes(setting.name)) return setting.default
  return setting.value
}

/** Aplica un valor; si vuelve a ser el efectivo (y no se restablecía), deja de ser un cambio. */
export function setValue(draft: SettingsDraft, setting: Setting, value: unknown): SettingsDraft {
  const values = { ...draft.values }
  const reset = draft.reset.filter((n) => n !== setting.name)
  if (!setting.secret && same(value, setting.value)) {
    delete values[setting.name]
  } else {
    values[setting.name] = value
  }
  return { values, reset }
}

export function resetField(draft: SettingsDraft, name: string): SettingsDraft {
  const values = { ...draft.values }
  delete values[name]
  return { values, reset: [...draft.reset.filter((n) => n !== name), name] }
}

export function undoField(draft: SettingsDraft, name: string): SettingsDraft {
  const values = { ...draft.values }
  delete values[name]
  return { values, reset: draft.reset.filter((n) => n !== name) }
}

export const isDirty = (draft: SettingsDraft) =>
  Object.keys(draft.values).length > 0 || draft.reset.length > 0

export const toChanges = (draft: SettingsDraft): SettingsChanges => ({
  values: draft.values,
  reset: draft.reset,
})

/** Texto de un valor (el por defecto): listas separadas por comas, sí/no, «sin valor». */
export function formatValue(
  value: unknown,
  words: { yes: string; no: string; none: string },
): string {
  if (value === null || value === undefined || value === '') return words.none
  if (typeof value === 'boolean') return value ? words.yes : words.no
  if (Array.isArray(value)) return value.length ? value.join(', ') : words.none
  if (typeof value === 'number') return value.toLocaleString('es-ES')
  return String(value)
}

/** Errores de `invalid_settings` (`[{field, message}]`) por campo. */
export function fieldErrors(detail: unknown): Record<string, string> {
  if (!Array.isArray(detail)) return {}
  const errors: Record<string, string> = {}
  for (const item of detail) {
    if (item && typeof item === 'object' && 'field' in item && 'message' in item) {
      const { field, message } = item as { field: string; message: string }
      errors[field] = errors[field] ? `${errors[field]} ${message}` : message
    }
  }
  return errors
}
