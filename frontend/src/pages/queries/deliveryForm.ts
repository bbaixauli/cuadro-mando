import type { Delivery, DeliveryIn } from '../../api/deliveries'
import type { components } from '../../api/schema'

export type ExportFormat = components['schemas']['ExportFormat']
export type DeliveryKind = components['schemas']['DeliveryKind']

/** Tipos de envío que se pueden crear desde la pantalla, en el orden del menú. */
export const DELIVERY_KINDS = [
  'email',
  'smb',
  'ftp',
  'sftp',
  'rest',
] as const satisfies readonly DeliveryKind[]
export type CreatableKind = (typeof DELIVERY_KINDS)[number]

/** Los mismos valores por defecto que el servidor (``deliveries/options.py``). */
export const DEFAULT_SUBJECT = '{consulta} ({fecha})'
export const DEFAULT_BODY = 'Resultado de la consulta «{consulta}» del {fecha}: {filas} filas.'

export interface DeliveryForm {
  kind: DeliveryKind
  name: string
  /** Destino (id en texto, para el Select); solo en los tipos que no son correo. */
  target_id: string | null
  /** Subcarpeta dentro de la del destino (plantilla). */
  folder: string
  export_format: ExportFormat
  csv_delimiter: ',' | ';'
  zip: boolean
  file_name: string
  to: string[]
  cc: string[]
  bcc: string[]
  subject: string
  body: string
  skip_empty: boolean
  failure_emails: string[]
  enabled: boolean
}

export const EMPTY: DeliveryForm = {
  kind: 'email',
  name: '',
  target_id: null,
  folder: '',
  export_format: 'xlsx',
  csv_delimiter: ';',
  zip: false,
  file_name: '',
  to: [],
  cc: [],
  bcc: [],
  subject: DEFAULT_SUBJECT,
  body: DEFAULT_BODY,
  skip_empty: false,
  failure_emails: [],
  enabled: true,
}

const strings = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : []

export function formOf(delivery: Delivery): DeliveryForm {
  const o = delivery.options as Record<string, unknown>
  return {
    kind: delivery.kind,
    name: delivery.name,
    target_id: delivery.target ? String(delivery.target.id) : null,
    folder: typeof o.folder === 'string' ? o.folder : '',
    export_format: delivery.export_format,
    csv_delimiter: o.csv_delimiter === ',' ? ',' : ';',
    zip: o.zip === true,
    file_name: delivery.file_name ?? '',
    to: strings(o.to),
    cc: strings(o.cc),
    bcc: strings(o.bcc),
    subject: typeof o.subject === 'string' ? o.subject : DEFAULT_SUBJECT,
    body: typeof o.body === 'string' ? o.body : DEFAULT_BODY,
    skip_empty: delivery.skip_empty,
    failure_emails: strings(o.failure_emails),
    enabled: delivery.enabled,
  }
}

export function bodyOf(form: DeliveryForm): DeliveryIn {
  const common = {
    csv_delimiter: form.csv_delimiter,
    zip: form.zip,
    failure_emails: form.failure_emails,
  }
  const email = form.kind === 'email'
  return {
    name: form.name.trim(),
    kind: form.kind,
    target_id: email || form.target_id === null ? null : Number(form.target_id),
    export_format: form.export_format,
    file_name: form.file_name.trim() || null,
    enabled: form.enabled,
    skip_empty: form.skip_empty,
    options: email
      ? {
          to: form.to,
          cc: form.cc,
          bcc: form.bcc,
          subject: form.subject.trim() || DEFAULT_SUBJECT,
          body: form.body,
          ...common,
        }
      : form.kind === 'rest'
        ? common
        : { folder: form.folder.trim(), ...common },
  }
}
