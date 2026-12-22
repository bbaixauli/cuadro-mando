import { expect, test as setup } from '@playwright/test'
import { ADMIN_INITIAL_PASSWORD, ADMIN_PASSWORD, ADMIN_STATE, ADMIN_USER } from './support'

/**
 * Deja al administrador con una contraseña definitiva y guarda su sesión.
 * Idempotente: si ya se cambió la contraseña inicial en una ejecución anterior, solo inicia sesión.
 */
setup('sesión de administrador', async ({ request }) => {
  let login = await request.post('/api/v1/auth/login', {
    data: { username: ADMIN_USER, password: ADMIN_PASSWORD },
  })
  if (!login.ok()) {
    login = await request.post('/api/v1/auth/login', {
      data: { username: ADMIN_USER, password: ADMIN_INITIAL_PASSWORD },
    })
    expect(login.ok(), await login.text()).toBeTruthy()
    const { csrf_token } = (await login.json()) as { csrf_token: string }
    const change = await request.post('/api/v1/auth/password', {
      data: { current_password: ADMIN_INITIAL_PASSWORD, new_password: ADMIN_PASSWORD },
      headers: { 'X-CSRF-Token': csrf_token },
    })
    expect(change.status(), await change.text()).toBe(204)
  }
  await request.storageState({ path: ADMIN_STATE })
})
