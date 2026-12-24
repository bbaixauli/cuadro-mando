import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, expectAccessible, unique } from './support'

test('la página de inicio muestra la cabecera, el menú y el usuario', async ({ page }) => {
  await page.goto('/')

  await expect(page).toHaveTitle('Inicio – Cuadro de mando')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Inicio')
  const menu = page.getByRole('navigation', { name: 'Menú principal' })
  await expect(menu.getByRole('link', { name: 'Inicio' })).toBeVisible()
  await expect(menu.getByRole('link', { name: 'Usuarios' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Menú de usuario' })).toBeVisible()
})

test('el administrador ve el estado compacto del sistema y sus favoritos y usados', async ({
  page,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const nombre = unique('Inicio')
  const cuadro = await (
    await admin.post('/api/v1/dashboards', { data: { name: nombre, spec: {} } })
  ).json()
  await admin.post(`/api/v1/dashboards/${cuadro.id}/publish`)

  // Abrirlo lo deja en «Usados recientemente»; la estrella, en «Favoritos».
  await page.goto(`/cuadros/${cuadro.id}`)
  await page.getByRole('button', { name: `Añadir a favoritos: ${nombre}` }).click()
  await expect(page.getByRole('button', { name: `Quitar de favoritos: ${nombre}` })).toBeVisible()
  await page.goto('/')
  await expect(page.getByText('Hola, ')).toBeVisible()
  const favoritos = page.getByRole('region', { name: 'Favoritos' })
  await expect(favoritos.getByRole('link', { name: nombre })).toBeVisible()
  const recientes = page.getByRole('region', { name: 'Usados recientemente' })
  await expect(recientes.getByRole('link', { name: nombre }).first()).toBeVisible()

  const sistema = page.getByRole('region', { name: 'Sistema' })
  await expect(sistema.getByText('BBDD interna: Disponible')).toBeVisible()
  await expect(sistema.getByText('Redis: Disponible')).toBeVisible()
  await expect(sistema.getByText(/Workers: \d+ activos?/)).toBeVisible()
  await expect(sistema.getByRole('link', { name: 'Ver el estado del sistema' })).toBeVisible()
  await expectAccessible(page, 'inicio')

  await admin.delete(`/api/v1/dashboards/${cuadro.id}`)
  await admin.dispose()
})

test('sin «Ver el estado del sistema en el inicio» no se ve el estado', async ({
  browser,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const username = unique('lectora')
  const password = 'Lectora-E2E-Clave-2026'
  const creado = await admin.post('/api/v1/users', {
    data: { username, display_name: 'Lectora E2E', password, must_change_password: false },
  })
  expect(creado.status(), await creado.text()).toBe(201)
  await admin.dispose()

  const context = await browser.newContext({ storageState: ANONYMOUS })
  const page = await context.newPage()
  await page.goto('/login')
  await page.getByLabel('Usuario', { exact: true }).fill(username)
  await page.getByLabel('Contraseña', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Entrar' }).click()
  await expect(page.getByText('Hola, Lectora E2E.')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Favoritos' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Sistema' })).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Consultas planificadas' })).toHaveCount(0)
  await context.close()
})

test('las rutas desconocidas muestran la página 404', async ({ page }) => {
  await page.goto('/no/existe')

  await expect(page.getByRole('heading', { name: 'Página no encontrada' })).toBeVisible()
  await page.getByRole('link', { name: 'Volver al inicio' }).click()
  await expect(page).toHaveURL('/')
})

test('el menú se despliega en móvil', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/no/existe')

  const menu = page.getByRole('navigation', { name: 'Menú principal' })
  await expect(menu).not.toBeInViewport()
  await page.getByRole('button', { name: 'Mostrar u ocultar el menú' }).click()
  await expect(menu).toBeInViewport()
  await menu.getByRole('link', { name: 'Inicio' }).click()
  await expect(page).toHaveURL('/')
})
