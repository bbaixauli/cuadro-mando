import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { AuditEvent } from '../../api/audit'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const catalog = {
  actions: ['auth.login', 'auth.logout', 'role.create'],
  results: ['success', 'failure', 'denied'],
  object_types: ['user', 'role', 'token'],
}

function event(overrides: Partial<AuditEvent> = {}): AuditEvent {
  return {
    id: 1,
    occurred_at: '2026-12-01T10:00:00Z',
    user_id: 1,
    username: 'ana',
    action: 'auth.login',
    result: 'success',
    object_type: null,
    object_id: null,
    object_name: null,
    client_ip: '10.0.0.5',
    user_agent: 'Navegador/1.0',
    request_id: 'abc123',
    duration_ms: 42,
    detail: { source: 'local' },
    ...overrides,
  }
}

function auditApi(events: AuditEvent[]) {
  return {
    ...sessionHandlers(makeUser({ id: 9, username: 'auditora' }), ['audit.view']),
    'GET /api/v1/audit/catalog': () => jsonResponse(catalog),
    'GET /api/v1/audit/events': () =>
      jsonResponse({ items: events, total: events.length, offset: 0, limit: 50 }),
  }
}

describe('auditoría', () => {
  it('lista los eventos y muestra el detalle', async () => {
    mockFetch(
      auditApi([
        event({
          id: 2,
          username: 'jefa',
          action: 'role.create',
          object_type: 'role',
          object_id: '7',
          object_name: 'Ventas',
          detail: { permissions: ['queries.create'] },
        }),
        event({ result: 'failure', detail: { reason: 'invalid_credentials' } }),
      ]),
    )
    renderApp({ path: '/admin/auditoria' })

    const tabla = await screen.findByRole('table')
    const fila = (await within(tabla).findByText('Alta de rol')).closest('tr')!
    expect(within(fila).getByText('Ventas')).toBeInTheDocument()
    expect(within(fila).getByText('Rol')).toBeInTheDocument()
    expect(within(fila).getByText('Correcto')).toBeInTheDocument()
    const fallo = within(tabla).getByText('Fallido').closest('tr')!
    expect(within(fallo).getByText('Inicio de sesión')).toBeInTheDocument()
    expect(screen.getByText('2 eventos')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Ver el detalle del evento 1' }))

    expect(screen.getByText(/invalid_credentials/)).toBeInTheDocument()
    expect(screen.getByText('Navegador/1.0')).toBeInTheDocument()
    expect(screen.getByText('42 ms')).toBeInTheDocument()
  })

  it('envía los filtros a la API', async () => {
    const requests = mockFetch(auditApi([]))
    renderApp({ path: '/admin/auditoria' })

    expect(await screen.findByText('No hay eventos con estos filtros.')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Filtrar por usuario'), 'ana')
    await userEvent.click(screen.getByRole('combobox', { name: 'Resultado' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Fallido' }))

    await waitFor(() => {
      const url = new URL(requests.at(-1)!.url)
      expect(url.pathname).toBe('/api/v1/audit/events')
      expect(url.searchParams.get('username')).toBe('ana')
      expect(url.searchParams.get('result')).toBe('failure')
      expect(url.searchParams.get('offset')).toBe('0')
    })
  })

  it('descarga los eventos filtrados y avisa si se cortan', async () => {
    const createObjectURL = vi.fn(() => 'blob:x')
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() }))
    const requests = mockFetch({
      ...auditApi([event()]),
      'GET /api/v1/audit/events/export': () =>
        new Response('Fecha;Usuario\r\n', {
          headers: {
            'Content-Disposition': 'attachment; filename="auditoria-20261223-1000.csv"',
            'X-Truncated': 'true',
          },
        }),
    })
    renderApp({ path: '/admin/auditoria' })
    await screen.findByText('1 evento')
    await userEvent.type(screen.getByLabelText('Filtrar por usuario'), 'ana')
    // La descarga usa los mismos filtros que la búsqueda (tras la espera del campo de texto).
    await waitFor(() => expect(requests.at(-1)!.url).toContain('username=ana'))
    await userEvent.click(screen.getByRole('button', { name: 'Descargar' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'CSV' }))

    expect(await screen.findByText(/se han incluido los más recientes/)).toBeInTheDocument()
    expect(createObjectURL).toHaveBeenCalled()
    const url = new URL(requests.find((r) => r.url.includes('/export'))!.url)
    expect(url.searchParams.get('username')).toBe('ana')
    expect(url.searchParams.get('format')).toBe('csv')
    expect(url.searchParams.get('csv_delimiter')).toBe(';')
  })

  it('sin el permiso no aparece en el menú', async () => {
    mockFetch(sessionHandlers(makeUser(), []))
    renderApp({ path: '/' })

    expect(await screen.findByRole('navigation')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Auditoría' })).not.toBeInTheDocument()
  })
})
