import { expect, test } from '@playwright/test'
import { ANONYMOUS, unique } from './support'

test('crea un token de API, lo usa una integración y se revoca', async ({ page, playwright }) => {
  const name = unique('Integración')
  await page.goto('/')
  await page.getByRole('button', { name: 'Menú de usuario' }).click()
  await page.getByRole('menuitem', { name: 'Tokens de API' }).click()
  await expect(page).toHaveURL('/tokens')

  await page.getByRole('button', { name: 'Nuevo token' }).click()
  const crear = page.getByRole('dialog', { name: 'Nuevo token' })
  await crear.getByLabel('Nombre').fill(name)
  await crear.getByRole('button', { name: 'Guardar' }).click()
  const creado = page.getByRole('dialog', { name: 'Token creado' })
  const valor = (await creado.getByLabel('Valor del token').textContent())?.trim() ?? ''
  expect(valor).toMatch(/^cm_[0-9a-f]{8}_/)
  await creado.getByRole('button', { name: 'Hecho' }).click()

  // Una integración, sin cookies, con el token en la cabecera
  // Sin cookies: el contexto heredaría el storageState de la configuración (sesión de admin).
  const api = await playwright.request.newContext({
    baseURL: page.url(),
    storageState: ANONYMOUS,
    extraHTTPHeaders: { Authorization: `Bearer ${valor}` },
  })
  const whoami = await api.get('/api/v1/auth/whoami')
  expect(whoami.status()).toBe(200)
  expect((await whoami.json()) as object).toMatchObject({
    user: { username: 'admin' },
    scopes: ['read'],
  })
  expect((await api.get('/api/v1/users')).status()).toBe(401) // la administración no acepta tokens

  const fila = page.getByRole('row', { name: new RegExp(name) })
  await expect(fila).toContainText('Activo')
  await fila.getByRole('button', { name: `Revocar el token ${name}` }).click()
  await expect(fila).toContainText('Revocado')
  expect((await api.get('/api/v1/auth/whoami')).status()).toBe(401)
  await api.dispose()
})
