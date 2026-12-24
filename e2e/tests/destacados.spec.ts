import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, unique } from './support'

test('destaca un cuadro para un rol con bienvenida y solo lo ve ese rol', async ({
  page,
  browser,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const nombre = unique('Dirección')
  const cuadro = await (
    await admin.post('/api/v1/dashboards', { data: { name: nombre, spec: {} } })
  ).json()
  await admin.post(`/api/v1/dashboards/${cuadro.id}/publish`)
  const rolNombre = unique('Directivos')
  const rol = await (await admin.post('/api/v1/roles', { data: { name: rolNombre } })).json()
  const password = 'Destacados-E2E-Clave-2026'
  const usuarios: Record<string, number> = {}
  for (const [username, roles] of [
    [unique('directora'), [rol.id]],
    [unique('otra'), []],
  ] as const) {
    const creado = await admin.post('/api/v1/users', {
      data: {
        username,
        display_name: username,
        password,
        must_change_password: false,
        role_ids: roles,
      },
    })
    expect(creado.status(), await creado.text()).toBe(201)
    usuarios[username] = (await creado.json()).id
  }
  const [directora, otra] = Object.keys(usuarios)
  await admin.put(`/api/v1/sharing/dashboard/${cuadro.id}/roles/${rol.id}`, {
    data: { permissions: ['view'] },
  })

  try {
    await page.goto('/admin/apariencia')
    await page.getByRole('tab', { name: 'Página de inicio' }).click()
    await page.getByLabel(/^Texto de bienvenida/).fill('Bienvenidos.\nDatos de cada noche.')
    await page.getByRole('button', { name: 'Añadir enlace' }).click()
    await page.getByRole('textbox', { name: /^Texto del enlace 1/ }).fill('Soporte')
    await page.getByRole('textbox', { name: /^Dirección del enlace 1/ }).fill('/consultas')
    await page.getByRole('combobox', { name: 'Destacar' }).fill(nombre)
    await page.getByRole('option', { name: nombre }).click()
    await page.getByRole('combobox', { name: `Roles para los que se destaca ${nombre}` }).click()
    await page.getByRole('option', { name: rolNombre }).click()
    await page.getByRole('button', { name: 'Guardar la página de inicio' }).click()
    await expect(page.getByText('Página de inicio guardada')).toBeVisible()

    for (const [username, loVe] of [
      [directora, true],
      [otra, false],
    ] as const) {
      const context = await browser.newContext({ storageState: ANONYMOUS })
      const usuario = await context.newPage()
      await usuario.goto('/login')
      await usuario.getByLabel('Usuario', { exact: true }).fill(username!)
      await usuario.getByLabel('Contraseña', { exact: true }).fill(password)
      await usuario.getByRole('button', { name: 'Entrar' }).click()
      const bienvenida = usuario.getByRole('region', { name: 'Bienvenida' })
      await expect(bienvenida.getByText('Datos de cada noche.')).toBeVisible()
      await expect(bienvenida.getByRole('link', { name: 'Soporte' })).toHaveAttribute(
        'href',
        '/consultas',
      )
      const destacados = usuario.getByRole('region', { name: 'Destacados' })
      await expect(destacados.getByRole('link', { name: nombre })).toHaveCount(loVe ? 1 : 0)
      await context.close()
    }
  } finally {
    // La página de inicio es común a todas las pruebas: se deja como estaba.
    await admin.put('/api/v1/home-settings', { data: { welcome: {}, featured: [] } })
    await admin.delete(`/api/v1/dashboards/${cuadro.id}`)
    await admin.dispose()
  }
})
