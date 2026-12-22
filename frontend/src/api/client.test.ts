import { describe, expect, it, vi } from 'vitest'
import { jsonResponse } from '../test/render'
import { api } from './client'
import { ApiError, NetworkError } from './errors'

describe('cliente de la API', () => {
  it('devuelve los datos de una respuesta correcta', async () => {
    vi.stubGlobal('fetch', async () =>
      jsonResponse({ name: 'cuadro-mando', version: '0.1.0', environment: 'test' }),
    )

    const { data } = await api.GET('/api/v1/info')

    expect(data?.version).toBe('0.1.0')
  })

  it('convierte el formato de error común en ApiError', async () => {
    vi.stubGlobal('fetch', async () =>
      jsonResponse(
        {
          error: { code: 'forbidden', message: 'Sin permiso', detail: { x: 1 }, request_id: 'r1' },
        },
        403,
      ),
    )

    const error = await api.GET('/api/v1/info').catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 403,
      code: 'forbidden',
      message: 'Sin permiso',
      detail: { x: 1 },
      requestId: 'r1',
    })
  })

  it('tolera respuestas de error sin JSON', async () => {
    vi.stubGlobal('fetch', async () => new Response('Bad gateway', { status: 502 }))

    const error = await api.GET('/api/v1/info').catch((e: unknown) => e)

    expect(error).toMatchObject({ status: 502, code: 'unknown_error', message: 'Error 502' })
  })

  it('convierte los fallos de red en NetworkError', async () => {
    vi.stubGlobal('fetch', async () => {
      throw new TypeError('Failed to fetch')
    })

    const error = await api.GET('/api/v1/info').catch((e: unknown) => e)

    expect(error).toBeInstanceOf(NetworkError)
  })
})
