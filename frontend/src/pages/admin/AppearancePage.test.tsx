import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { type Appearance, DEFAULT_APPEARANCE } from '../../api/appearance'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const admin = makeUser({ id: 1, username: 'jefa', is_superuser: true })

function appearance(overrides: Partial<Appearance> = {}): Appearance {
  return { ...structuredClone(DEFAULT_APPEARANCE), ...overrides }
}

describe('apariencia', () => {
  it('guarda los cambios y avisa del contraste insuficiente antes de enviar', async () => {
    const requests = mockFetch({
      ...sessionHandlers(admin),
      'GET /api/v1/appearance': () => jsonResponse(appearance()),
      'PUT /api/v1/appearance': async (request) =>
        jsonResponse({ ...appearance(), ...(await request.json()) }),
    })
    renderApp({ path: '/admin/apariencia' })

    const nombre = await screen.findByLabelText(/^Nombre de la aplicación/)
    await userEvent.clear(nombre)
    await userEvent.type(nombre, 'Portal de datos')

    // Un texto gris claro no llega a 4,5:1 sobre blanco: aparece el aviso con la relación.
    const texto = screen.getByLabelText('Texto')
    await userEvent.clear(texto)
    await userEvent.type(texto, '#aaaaaa')
    const aviso = await screen.findByRole('alert')
    expect(
      within(aviso).getByText(/«Texto» sobre «Fondo» tiene un contraste de 2,32:1/),
    ).toBeVisible()
    expect(screen.getAllByLabelText(/^Contraste [\d,]+:1, insuficiente/)[0]).toBeInTheDocument()

    await userEvent.clear(texto)
    await userEvent.type(texto, '#1a1a1a')
    await waitFor(() => expect(screen.queryByText(/Contraste insuficiente/)).toBeNull())

    await userEvent.click(screen.getByRole('radio', { name: 'Color de marca' }))
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Apariencia guardada')).toBeVisible()

    const put = requests.find((r) => r.method === 'PUT')!
    const body = await put.json()
    expect(body.app_name).toBe('Portal de datos')
    expect(body.header).toBe('brand')
    expect(body.colors.light.texto).toBe('#1a1a1a')
    expect(body).not.toHaveProperty('images')
    // El nombre nuevo pasa a la cabecera y al título de la pestaña.
    await waitFor(() => expect(document.title).toBe('Apariencia – Portal de datos'))
  })

  it('muestra los pares que rechaza el servidor', async () => {
    mockFetch({
      ...sessionHandlers(admin),
      'GET /api/v1/appearance': () => jsonResponse(appearance()),
      'PUT /api/v1/appearance': () =>
        jsonResponse(
          {
            error: {
              code: 'insufficient_contrast',
              message: 'Hay colores sin contraste suficiente',
              detail: [
                {
                  scheme: 'dark',
                  color: 'enlace',
                  background: 'fondo-alt',
                  ratio: 3.1,
                  minimum: 4.5,
                },
              ],
            },
          },
          422,
        ),
    })
    renderApp({ path: '/admin/apariencia' })

    await userEvent.click(await screen.findByRole('button', { name: 'Guardar' }))
    expect(
      await screen.findByText(
        /Modo oscuro: «Enlace» sobre «Fondo alternativo» tiene un contraste de 3,1:1/,
      ),
    ).toBeVisible()
  })

  it('importa un fichero JSON exportado', async () => {
    const requests = mockFetch({
      ...sessionHandlers(admin),
      'GET /api/v1/appearance': () => jsonResponse(appearance()),
      'POST /api/v1/appearance/import': () =>
        jsonResponse(appearance({ app_name: 'Importada', organization: 'Ayuntamiento' })),
    })
    const { container } = renderApp({ path: '/admin/apariencia' })
    await screen.findByRole('button', { name: 'Importar' })

    const settings = { ...appearance(), app_name: 'Importada' } as Partial<Appearance>
    delete settings.images
    const file = new File([JSON.stringify(settings)], 'apariencia.json', {
      type: 'application/json',
    })
    const input = container.ownerDocument.querySelector<HTMLInputElement>(
      'input[type=file][accept*=json]',
    )!
    fireEvent.change(input, { target: { files: [file] } })

    expect(await screen.findByText('Apariencia importada')).toBeVisible()
    const post = requests.find((r) => r.method === 'POST')!
    const enviado = await post.json()
    expect(enviado.app_name).toBe('Importada')
    expect(enviado).not.toHaveProperty('images')
    expect(screen.getByLabelText(/^Nombre de la aplicación/)).toHaveValue('Importada')
    expect(screen.getByLabelText(/^Organización/)).toHaveValue('Ayuntamiento')
  })

  it('rechaza un fichero que no es JSON', async () => {
    mockFetch({
      ...sessionHandlers(admin),
      'GET /api/v1/appearance': () => jsonResponse(appearance()),
    })
    const { container } = renderApp({ path: '/admin/apariencia' })
    await screen.findByRole('button', { name: 'Importar' })
    const input = container.ownerDocument.querySelector<HTMLInputElement>(
      'input[type=file][accept*=json]',
    )!
    fireEvent.change(input, { target: { files: [new File(['no'], 'x.json')] } })
    expect(await screen.findByText('El fichero no es un JSON de apariencia válido')).toBeVisible()
  })

  it('aparece en el menú solo con el permiso de apariencia', async () => {
    mockFetch({
      ...sessionHandlers(makeUser(), ['appearance.manage']),
      'GET /api/v1/appearance': () => jsonResponse(appearance()),
    })
    renderApp({ path: '/' })
    await userEvent.click(await screen.findByRole('link', { name: 'Apariencia' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Apariencia' })).toBeVisible()
  })

  it('no aparece en el menú sin el permiso', async () => {
    mockFetch({
      ...sessionHandlers(makeUser(), ['audit.view']),
      'GET /api/v1/appearance': () => jsonResponse(appearance()),
    })
    renderApp({ path: '/' })
    expect(await screen.findByRole('link', { name: 'Auditoría' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Apariencia' })).toBeNull()
  })
})

describe('apariencia aplicada', () => {
  const configured = appearance({
    app_name: 'Portal de datos',
    subtitle: 'Datos abiertos municipales',
    organization: 'Ayuntamiento de Ejemplo',
    header: 'brand',
    footer: {
      unit: 'Servicio de Informática',
      accessibility_url: 'https://example.org/accesibilidad',
      support_text: 'Extensión 1234',
      support_url: null,
    },
    login_notice: 'Acceso reservado al personal municipal.',
    images: { logo_light: 'a'.repeat(64), logo_dark: 'b'.repeat(64), favicon: 'c'.repeat(64) },
  })

  it('pone en la cabecera el nombre, el logo en negativo y el pie configurado', async () => {
    mockFetch({
      ...sessionHandlers(admin),
      'GET /api/v1/appearance': () => jsonResponse(configured),
    })
    renderApp({ path: '/' })

    const logo = await screen.findByRole('img', { name: 'Ayuntamiento de Ejemplo' })
    expect(logo).toHaveAttribute('src', `/api/v1/appearance/images/logo_dark?v=${'b'.repeat(12)}`)
    const header = document.querySelector('header')!
    expect(header).toHaveAttribute('data-brand')
    expect(within(header).getByText('Portal de datos')).toBeVisible()
    expect(within(header).getByText('Datos abiertos municipales')).toBeVisible()
    expect(screen.getByText(/Servicio de Informática/)).toBeVisible()
    expect(screen.getByRole('link', { name: 'Declaración de accesibilidad' })).toHaveAttribute(
      'href',
      'https://example.org/accesibilidad',
    )
    expect(screen.getByText(/Extensión 1234/)).toBeVisible()
    await waitFor(() =>
      expect(document.title).toBe('Inicio – Portal de datos – Ayuntamiento de Ejemplo'),
    )
  })

  it('muestra el aviso en la pantalla de acceso', async () => {
    mockFetch({
      ...sessionHandlers(null),
      'GET /api/v1/appearance': () => jsonResponse(configured),
    })
    renderApp({ path: '/login' })
    expect(await screen.findByText('Acceso reservado al personal municipal.')).toBeVisible()
    expect(screen.getByRole('img', { name: 'Ayuntamiento de Ejemplo' })).toBeVisible()
  })
})

describe('página de inicio', () => {
  it('guarda la bienvenida y un destacado para un rol, y avisa si el rol no lo ve', async () => {
    let guardado: unknown = null
    const settings = {
      welcome: { text: null, links: [] },
      featured: [],
      roles: [
        { id: 3, name: 'Dirección' },
        { id: 4, name: 'Lectores' },
      ],
    }
    mockFetch({
      ...sessionHandlers(admin),
      'GET /api/v1/home-settings': () => jsonResponse(settings),
      'PUT /api/v1/home-settings': async (request) => {
        guardado = await request.json()
        return jsonResponse({
          ...settings,
          welcome: { text: 'Hola a todos', links: [] },
          featured: [
            {
              object_type: 'dashboard',
              object_id: 7,
              role_ids: [3],
              name: 'Cuadro de la Dirección',
              roles_without_access: [3],
              unpublished: false,
            },
          ],
        })
      },
      'GET /api/v1/dashboards': () =>
        jsonResponse([
          {
            id: 7,
            name: 'Cuadro de la Dirección',
            description: null,
            owner: null,
            updated_at: '2026-12-01T10:00:00Z',
            published_at: '2026-12-01T10:00:00Z',
            unpublished_changes: false,
            permissions: ['view', 'edit'],
            system: false,
          },
        ]),
      'GET /api/v1/queries': () => jsonResponse([]),
      'GET /api/v1/tables': () => jsonResponse([]),
      'GET /api/v1/datasets': () => jsonResponse([]),
    })
    renderApp({ path: '/admin/apariencia?pestana=inicio' })
    const user = userEvent.setup()

    await user.type(await screen.findByLabelText(/^Texto de bienvenida/), 'Hola a todos')
    await user.click(screen.getByRole('combobox', { name: 'Destacar' }))
    await user.click(await screen.findByRole('option', { name: 'Cuadro de la Dirección' }))
    await user.click(
      screen.getByRole('combobox', {
        name: 'Roles para los que se destaca Cuadro de la Dirección',
      }),
    )
    await user.click(await screen.findByRole('option', { name: 'Dirección' }))
    await user.click(screen.getByRole('button', { name: 'Guardar la página de inicio' }))

    expect(await screen.findByText(/No lo verán \(sin permiso sobre él\): Dirección/)).toBeVisible()
    expect(guardado).toEqual({
      welcome: { text: 'Hola a todos', links: [] },
      featured: [{ object_type: 'dashboard', object_id: 7, role_ids: [3] }],
    })
  })
})
