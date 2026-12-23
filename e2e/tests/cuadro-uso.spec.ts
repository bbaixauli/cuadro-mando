import { expect, test, type Browser } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, unique } from './support'

const PASSWORD = 'Uso-E2E-Clave-2026'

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

test('el cuadro de uso solo lo ven quienes consultan la auditoría', async ({
  browser,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const auditores = await (
    await api.post('/api/v1/roles', {
      data: { name: unique('Auditores'), permissions: ['audit.view'] },
    })
  ).json()
  const auditora = unique('auditora')
  const curioso = unique('curioso')
  for (const [username, roles] of [
    [auditora, [auditores.id]],
    [curioso, []],
  ] as const) {
    const creado = await api.post('/api/v1/users', {
      data: {
        username,
        display_name: username,
        password: PASSWORD,
        must_change_password: false,
        role_ids: roles,
      },
    })
    expect(creado.status(), await creado.text()).toBe(201)
  }

  // La auditora entra (queda en la auditoría) y se regeneran los datos de uso.
  const { context, page } = await login(browser, auditora)
  const generado = await api.post('/api/v1/audit/usage/refresh')
  expect(generado.status()).toBe(200)

  await page.getByRole('link', { name: 'Auditoría' }).click()
  await page.getByRole('link', { name: 'Cuadro de uso' }).click()
  await expect(page.getByRole('heading', { name: 'Uso de la aplicación' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Borrar' })).toHaveCount(0)
  const usuarios = page.getByRole('region', { name: 'Usuarios activos' })
  await expect(usuarios).toContainText(/\d/)
  const filtros = page.getByRole('region', { name: 'Filtros' })
  await expect(filtros.getByRole('combobox', { name: 'Periodo' })).toHaveValue('Últimos días')
  await expect(filtros).toContainText(/Del \d+\/\d+\/\d+ al /)

  // Filtrar por usuario: solo ella.
  await filtros.getByRole('combobox', { name: 'Usuario' }).fill(auditora)
  await page.getByRole('option', { name: auditora }).click()
  await expect(usuarios).toContainText('1')
  const personas = page.getByRole('region', { name: 'Usuarios con más actividad' })
  await personas.getByRole('button', { name: 'Ver como tabla' }).click()
  await expect(personas.getByRole('cell', { name: auditora })).toBeVisible()
  if (process.env.E2E_SCREENSHOTS) {
    await filtros.getByRole('button', { name: 'Restablecer' }).click()
    // Datos cargados y animaciones de los gráficos terminadas.
    await expect(page.getByRole('button', { name: 'Actualizar los datos' })).not.toHaveAttribute(
      'data-loading',
    )
    await page.waitForTimeout(1500)
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOTS}/uso.png`, fullPage: true })
  }
  await context.close()

  // Sin permiso de auditoría, ni aparece en la lista ni se abre.
  const uso = await (await api.get('/api/v1/audit/usage')).json()
  await api.dispose()
  const otro = await login(browser, curioso)
  await otro.page.goto('/cuadros')
  await expect(otro.page.getByText('Uso de la aplicación')).toHaveCount(0)
  await otro.page.goto(`/cuadros/${uso.dashboard_id}`)
  await expect(otro.page.getByText('Página no encontrada')).toBeVisible()
  await otro.context.close()
})
