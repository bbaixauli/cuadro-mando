import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Deliveries, Delivery, DeliveryRun } from '../../api/deliveries'
import type { QueryDetail } from '../../api/savedQueries'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'
import { bodyOf, DEFAULT_BODY, DEFAULT_SUBJECT, formOf } from './deliveryForm'

vi.mock('../../components/SqlEditor', () => ({
  SqlEditor: ({ label }: { label: string }) => <textarea aria-label={label} />,
}))

const detail: QueryDetail = {
  id: 7,
  name: 'Ventas por provincia',
  description: null,
  connection: { id: 3, name: 'Ventas', engine: 'postgresql' },
  owner: null,
  updated_at: '2026-12-01T10:00:00Z',
  permissions: ['view', 'edit', 'execute', 'download'],
  sql: 'SELECT * FROM ventas WHERE provincia = :provincia',
  parameters: [{ name: 'provincia', label: 'Provincia', type: 'string', required: true }],
  columns: [],
  on_demand: false,
  on_demand_interval: 300,
  version: 1,
  retention: {
    custom: false,
    policy: { last: 3, daily: 0, weekly: 0, monthly: 0 },
    default: { last: 3, daily: 0, weekly: 0, monthly: 0 },
  },
  dataset_id: null,
}

const delivery: Delivery = {
  id: 4,
  query_id: 7,
  name: 'Ventas a Dirección',
  kind: 'email',
  target: null,
  export_format: 'csv',
  file_name: 'ventas-{param.provincia}',
  options: {
    to: ['direccion@empresa.es'],
    cc: [],
    bcc: ['archivo@empresa.es'],
    subject: 'Ventas de {param.provincia}',
    body: DEFAULT_BODY,
    csv_delimiter: ';',
    zip: true,
    failure_emails: [],
  },
  enabled: true,
  skip_empty: false,
  created_by: 'ana',
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:00:00Z',
  last_run: null,
}

const run = (over: Partial<DeliveryRun>): DeliveryRun => ({
  id: 1,
  delivery_id: 4,
  delivery_name: 'Ventas a Dirección',
  kind: 'email',
  snapshot_id: 10,
  status: 'success',
  attempt: 1,
  created_at: '2026-12-02T06:00:05Z',
  started_at: '2026-12-02T06:00:05Z',
  finished_at: '2026-12-02T06:00:06Z',
  file_name: 'ventas-Valencia.zip',
  row_count: 1234,
  size_bytes: 20480,
  truncated: false,
  error: null,
  detail: { attached: true },
  triggered_by: null,
  link: null,
  ...over,
})

const list = (over: Partial<Deliveries> = {}): Deliveries => ({
  items: [],
  can_manage: true,
  scheduled: true,
  parameters: ['provincia'],
  mail: {
    enabled: true,
    allowed_domains: ['empresa.es'],
    max_attachment_mb: 10,
    public_url: true,
    link_days: 7,
  },
  ...over,
})

function api(
  deliveries: Deliveries,
  extra: Record<string, (r: Request) => Response | Promise<Response>> = {},
  permissions: Parameters<typeof sessionHandlers>[1] = ['deliveries.manage'],
) {
  return {
    ...sessionHandlers(makeUser({ id: 9 }), permissions),
    'GET /api/v1/queries/7': () => jsonResponse(detail),
    'GET /api/v1/queries/7/schedule': () => jsonResponse(null),
    'GET /api/v1/queries/7/runs': () => jsonResponse([]),
    'GET /api/v1/queries/7/deliveries': () => jsonResponse(deliveries),
    'GET /api/v1/queries/7/deliveries/runs': () => jsonResponse([]),
    ...extra,
  }
}

async function openTab() {
  renderApp({ path: '/consultas/7' })
  await userEvent.click(await screen.findByRole('tab', { name: 'Planificación' }))
}

describe('formulario de envíos', () => {
  it('convierte un envío en formulario y vuelta', () => {
    const form = formOf(delivery)
    expect(form.bcc).toEqual(['archivo@empresa.es'])
    expect(form.zip).toBe(true)
    expect(bodyOf({ ...form, subject: '  ', file_name: ' ' })).toEqual({
      name: 'Ventas a Dirección',
      kind: 'email',
      target_id: null,
      export_format: 'csv',
      file_name: null,
      enabled: true,
      skip_empty: false,
      options: { ...delivery.options, subject: DEFAULT_SUBJECT },
    })
  })
})

describe('envíos de una consulta', () => {
  it('crea un envío por correo', async () => {
    const requests = mockFetch(
      api(list(), {
        'POST /api/v1/queries/7/deliveries': () => jsonResponse({ ...delivery, id: 5 }, 201),
      }),
    )
    await openTab()
    expect(await screen.findByText('La consulta no tiene envíos.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo envío' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Por correo' }))

    const dialog = await screen.findByRole('dialog', { name: 'Nuevo envío por correo' })
    const form = within(dialog)
    expect(form.getByText('Solo direcciones de empresa.es.')).toBeInTheDocument()
    expect(form.getByText(/\{param\.provincia\}/)).toBeInTheDocument()
    await userEvent.type(form.getByRole('textbox', { name: /^Nombre del envío/ }), 'Diario')
    await userEvent.type(form.getByRole('combobox', { name: /^Para/ }), 'ana@empresa.es{enter}')
    await userEvent.click(form.getByRole('switch', { name: 'Comprimir en ZIP' }))
    await userEvent.click(form.getByRole('button', { name: 'Guardar el envío' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    // El aviso de «guardado» tiene un botón de cerrar con nombre (axe: button-name).
    const aviso = (await screen.findByText('Envío guardado.')).closest('.mantine-Notification-root')
    expect(within(aviso as HTMLElement).getByRole('button', { name: 'Cerrar' })).toBeInTheDocument()
    const post = requests.find((r) => r.method === 'POST')!
    const body = (await post.json()) as Record<string, unknown>
    expect(body).toMatchObject({
      name: 'Diario',
      kind: 'email',
      export_format: 'xlsx',
      file_name: null,
      options: { to: ['ana@empresa.es'], zip: true, subject: DEFAULT_SUBJECT },
    })
  })

  it('crea un envío a una carpeta de red', async () => {
    const requests = mockFetch(
      api(list(), {
        'GET /api/v1/delivery-targets/available': () =>
          jsonResponse([
            {
              id: 2,
              name: 'NAS Contabilidad',
              description: null,
              kind: 'smb',
              address: '\\\\nas\\conta',
            },
          ]),
        'POST /api/v1/queries/7/deliveries': () => jsonResponse({ ...delivery, id: 6 }, 201),
      }),
    )
    await openTab()
    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo envío' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'A una carpeta de red' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo envío a una carpeta de red' })
    const form = within(dialog)
    expect(form.queryByRole('combobox', { name: /^Para/ })).not.toBeInTheDocument()
    await userEvent.type(form.getByRole('textbox', { name: /^Nombre del envío/ }), 'Al NAS')
    await userEvent.click(form.getByRole('combobox', { name: /^Destino/ }))
    await userEvent.click(await screen.findByRole('option', { name: /NAS Contabilidad/ }))
    await userEvent.type(
      form.getByRole('textbox', { name: /^Subcarpeta/ }),
      'ventas/{{param.provincia}',
    )
    await userEvent.click(form.getByRole('button', { name: 'Guardar el envío' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const post = requests.find((r) => r.method === 'POST')!
    expect(await post.json()).toMatchObject({
      name: 'Al NAS',
      kind: 'smb',
      target_id: 2,
      options: { folder: 'ventas/{param.provincia}' },
    })
  })

  it('muestra los problemas que devuelve el servidor', async () => {
    mockFetch(
      api(list(), {
        'POST /api/v1/queries/7/deliveries': () =>
          jsonResponse(
            {
              error: {
                code: 'invalid_delivery',
                message: 'Revisa el envío',
                detail: ['x@fuera.com: solo se puede enviar a empresa.es'],
              },
            },
            422,
          ),
      }),
    )
    await openTab()
    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo envío' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Por correo' }))
    const dialog = within(await screen.findByRole('dialog'))
    await userEvent.type(dialog.getByRole('textbox', { name: /^Nombre del envío/ }), 'x')
    await userEvent.type(dialog.getByRole('combobox', { name: /^Para/ }), 'x@fuera.com{enter}')
    await userEvent.click(dialog.getByRole('button', { name: 'Guardar el envío' }))
    const alert = await dialog.findByRole('alert')
    expect(alert).toHaveTextContent('Revisa el envío')
    expect(alert).toHaveTextContent('x@fuera.com: solo se puede enviar a empresa.es')
  })

  it('lista los envíos y el historial, y revoca un enlace', async () => {
    const enlace = run({
      id: 2,
      detail: { attached: false },
      size_bytes: 52_428_800,
      link: { expires_at: '2026-12-09T06:00:06Z', downloads: 3, active: true },
    })
    const requests = mockFetch(
      api(list({ items: [{ ...delivery, last_run: enlace }], scheduled: false }), {
        'GET /api/v1/queries/7/deliveries/runs': () =>
          jsonResponse([
            enlace,
            run({ id: 1, status: 'failed', error: 'El servidor rechaza las direcciones' }),
          ]),
        'DELETE /api/v1/queries/7/deliveries/runs/2/link': () =>
          jsonResponse({ ...enlace, link: { ...enlace.link!, active: false } }),
      }),
    )
    await openTab()

    const envios = await screen.findByRole('table', { name: 'Envíos' })
    expect(within(envios).getByText('direccion@empresa.es')).toBeInTheDocument()
    expect(within(envios).getByText('y 1 en copia oculta')).toBeInTheDocument()
    expect(within(envios).getByText('CSV (ZIP)')).toBeInTheDocument()
    expect(screen.getByText(/no tiene una planificación activa/)).toBeInTheDocument()

    const historial = await screen.findByRole('table', { name: 'Entregas' })
    expect(within(historial).getByText('El servidor rechaza las direcciones')).toBeInTheDocument()
    expect(within(historial).getByText('50 MB')).toBeInTheDocument()
    expect(within(historial).getByText(/Enlace hasta el .* \(3 descargas\)/)).toBeInTheDocument()
    expect(within(historial).getByText('Adjunto')).toBeInTheDocument()

    await userEvent.click(within(historial).getByRole('button', { name: 'Revocar el enlace' }))
    await waitFor(() =>
      expect(requests.some((r) => r.method === 'DELETE' && r.url.endsWith('/runs/2/link'))).toBe(
        true,
      ),
    )
  })

  it('crea un envío a un servicio REST, sin subcarpeta', async () => {
    const requests = mockFetch(
      api(list(), {
        'GET /api/v1/delivery-targets/available': () =>
          jsonResponse([
            {
              id: 5,
              name: 'API de Contabilidad',
              description: null,
              kind: 'rest',
              address: 'https://conta/api/ficheros',
            },
          ]),
        'POST /api/v1/queries/7/deliveries': () => jsonResponse({ ...delivery, id: 6 }, 201),
      }),
    )
    await openTab()
    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo envío' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'A un servicio REST' }))
    const form = within(
      await screen.findByRole('dialog', { name: 'Nuevo envío a un servicio REST' }),
    )
    expect(form.queryByRole('textbox', { name: /^Subcarpeta/ })).not.toBeInTheDocument()
    await userEvent.type(form.getByRole('textbox', { name: /^Nombre del envío/ }), 'A la API')
    await userEvent.click(form.getByRole('combobox', { name: /^Destino/ }))
    await userEvent.click(await screen.findByRole('option', { name: /API de Contabilidad/ }))
    await userEvent.click(form.getByRole('button', { name: 'Guardar el envío' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const body = await requests.find((r) => r.method === 'POST')!.json()
    expect(body).toMatchObject({ kind: 'rest', target_id: 5 })
    expect(body.options).not.toHaveProperty('folder')
  })

  it('reenvía una entrega terminada', async () => {
    const fallida = run({ id: 3, status: 'failed', error: 'El servicio respondió 503' })
    const requests = mockFetch(
      api(list({ items: [{ ...delivery, last_run: fallida }] }), {
        'GET /api/v1/queries/7/deliveries/runs': () =>
          jsonResponse([
            run({ id: 4, status: 'queued', triggered_by: 'ana', finished_at: null }),
            fallida,
          ]),
        'POST /api/v1/queries/7/deliveries/runs/3/resend': () =>
          jsonResponse(run({ id: 5, status: 'queued', triggered_by: 'ana' }), 202),
      }),
    )
    await openTab()
    const historial = await screen.findByRole('table', { name: 'Entregas' })
    expect(within(historial).getByText('Reenviada por ana')).toBeInTheDocument()
    // Solo las terminadas: la que está en cola no se puede reenviar.
    const botones = within(historial).getAllByRole('button', {
      name: 'Reenviar Ventas a Dirección',
    })
    expect(botones).toHaveLength(1)
    await userEvent.click(botones[0]!)
    await waitFor(() =>
      expect(requests.some((r) => r.method === 'POST' && r.url.endsWith('/runs/3/resend'))).toBe(
        true,
      ),
    )
    expect(await screen.findByText(/Entrega en cola/)).toBeInTheDocument()
  })

  it('sin el permiso se ven los envíos pero no se pueden cambiar', async () => {
    mockFetch(api(list({ items: [delivery], can_manage: false }), {}, []))
    await openTab()
    expect(await screen.findByRole('table', { name: 'Envíos' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Nuevo envío por correo' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Editar el envío/ })).toBeNull()
  })
})
