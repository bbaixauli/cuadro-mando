import { expect, test, type Browser } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, createStackConnection, unique } from './support'

const PASSWORD = 'Seguridad-E2E-Clave-2026'

async function login(browser: Browser, username: string) {
  const context = await browser.newContext({ storageState: ANONYMOUS })
  const page = await context.newPage()
  await page.goto('/login')
  await page.getByLabel('Usuario', { exact: true }).fill(username)
  await page.getByLabel('Contraseña', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Entrar' }).click()
  await expect(page.getByRole('navigation', { name: 'Menú principal' })).toBeVisible()
  return { context, page }
}

test('con seguridad de fila, dos usuarios ven datos distintos', async ({
  page,
  browser,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const query = await (
    await api.post('/api/v1/queries', {
      data: {
        name: unique('Usuarios'),
        connection_id: connection.id,
        sql: 'SELECT username, display_name FROM app_user',
      },
    })
  ).json()
  const role = await (
    await api.post('/api/v1/roles', { data: { name: unique('Lectores') } })
  ).json()
  const usernames = [unique('uno'), unique('dos')]
  for (const username of usernames) {
    const created = await api.post('/api/v1/users', {
      data: {
        username,
        display_name: username,
        password: PASSWORD,
        must_change_password: false,
        role_ids: [role.id],
      },
    })
    expect(created.status(), await created.text()).toBe(201)
  }
  await api.put(`/api/v1/sharing/query/${query.id}/roles/${role.id}`, {
    data: { permissions: ['view'] },
  })
  expect((await api.post(`/api/v1/queries/${query.id}/run`)).status()).toBe(202)
  await expect
    .poll(
      async () => (await (await api.get(`/api/v1/queries/${query.id}/runs`)).json())[0].status,
      { timeout: 30_000 },
    )
    .toBe('success')
  await api.dispose()

  // Regla para todos: cada usuario solo ve su fila (username = su usuario).
  await page.goto(`/consultas/${query.id}`)
  await page.getByRole('tab', { name: 'Seguridad' }).click()
  await page.getByRole('switch', { name: 'Activar la seguridad de fila' }).check()
  await page.getByRole('button', { name: 'Añadir regla', exact: true }).click()
  await page.getByRole('combobox', { name: 'Columna de la regla 1' }).click()
  await page.getByRole('option', { name: 'username' }).click()
  await page.getByRole('button', { name: 'Guardar seguridad' }).click()
  await expect(page.getByText('Seguridad guardada')).toBeVisible()

  for (const [i, username] of usernames.entries()) {
    const { context, page: user } = await login(browser, username)
    await user.goto(`/consultas/${query.id}`)
    await user.getByRole('tab', { name: 'Datos' }).click()
    const tabla = user.getByRole('table', { name: 'Datos' })
    await expect(tabla.getByRole('cell', { name: username, exact: true }).first()).toBeVisible()
    await expect(tabla.getByRole('cell', { name: usernames[1 - i]!, exact: true })).toHaveCount(0)
    await expect(tabla.getByRole('row')).toHaveCount(2) // cabecera + su fila
    await context.close()
  }
})
