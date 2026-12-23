import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { SystemSection } from '../../api/system'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const admin = makeUser({ id: 1, username: 'jefa', is_superuser: true })

function step(key: string, status: SystemSection['status'], message: string, hint?: string) {
  return {
    key,
    title: key,
    status,
    message,
    hint: hint ?? null,
    code: null,
    duration_ms: 1,
    detail: {},
  }
}

function section(
  key: string,
  title: string,
  group: SystemSection['group'],
  status: SystemSection['status'],
  steps: ReturnType<typeof step>[],
  disabled: string | null = null,
): SystemSection {
  return { key, title, group, status, disabled, duration_ms: 3, steps }
}

const estado = {
  ok: false,
  duration_ms: 812,
  checked_at: '2026-12-23T10:00:00Z',
  sections: [
    section('database', 'BBDD interna', 'app', 'ok', [step('connect', 'ok', 'postgresql 17')]),
    section('processes', 'Workers y planificador', 'app', 'failed', [
      step('workers', 'failed', 'No hay ningún worker activo.', 'Arranca el servicio worker.'),
    ]),
    section('ldap', 'LDAP', 'integrations', 'skipped', [], 'Desactivado.'),
    section('llm', 'LLM', 'integrations', 'warning', [
      step('config', 'warning', 'http://llm', 'La clave viaja sin cifrar.'),
    ]),
    section('connection:3', 'Ventas', 'sources', 'ok', [step('auth', 'ok', 'Autenticado')]),
  ],
}

describe('estado del sistema', () => {
  it('resume los apartados y abre los que fallan', async () => {
    let calls = 0
    mockFetch({
      ...sessionHandlers(admin),
      'GET /api/v1/system/status': () => {
        calls += 1
        return jsonResponse(estado)
      },
    })
    renderApp({ path: '/admin/estado' })

    expect(await screen.findByText('1 apartado con errores')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Integraciones' })).toBeVisible()
    // El que falla está abierto, con su pista; el resto muestra solo su resumen.
    const procesos = screen.getByText('Workers y planificador').closest('[data-section]')!
    expect(procesos).toHaveAttribute('data-status', 'failed')
    expect(within(procesos as HTMLElement).getByText('Arranca el servicio worker.')).toBeVisible()
    // Con avisos, el resumen es la pista del aviso.
    expect(screen.getAllByText('La clave viaja sin cifrar.')[0]).toBeVisible()
    expect(screen.getByText('Desactivado.')).toBeVisible()

    await userEvent.click(screen.getByRole('button', { name: 'Comprobar de nuevo' }))
    await screen.findByText('1 apartado con errores')
    expect(calls).toBe(2)
  })

  it('aparece en el menú para quien gestiona conexiones', async () => {
    mockFetch({
      ...sessionHandlers(admin),
      'GET /api/v1/system/status': () => jsonResponse({ ...estado, ok: true, sections: [] }),
    })
    renderApp({ path: '/' })

    await userEvent.click(await screen.findByRole('link', { name: 'Estado del sistema' }))
    expect(await screen.findByText('Todo funciona')).toBeVisible()
    expect(screen.getByText('No hay conexiones activas.')).toBeVisible()
  })
})
