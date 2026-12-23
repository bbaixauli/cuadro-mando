import { expect, test } from '@playwright/test'
import { ADMIN_STATE, ADMIN_USER, adminApi, unique } from './support'

test('crea una consulta con parámetros, la previsualiza y la guarda', async ({ page, baseURL }) => {
  // Conexión al PostgreSQL del propio stack (tabla app_user de la aplicación).
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const server = await (
    await api.post('/api/v1/db-servers', {
      data: {
        name: unique('PG'),
        engine: 'postgresql',
        host: 'postgres',
        database: 'cuadro_mando',
      },
    })
  ).json()
  const credential = await (
    await api.post('/api/v1/db-credentials', {
      data: { name: unique('Cred'), username: 'cuadro_mando', password: 'cuadro_mando' },
    })
  ).json()
  const connection = unique('Consultas')
  const created = await api.post('/api/v1/connections', {
    data: {
      name: connection,
      server_id: server.id,
      credential_id: credential.id,
      default_schema: 'public',
    },
  })
  expect(created.status(), await created.text()).toBe(201)
  await api.dispose()

  await page.goto('/consultas')
  await page.getByRole('link', { name: 'Nueva consulta' }).click()
  const name = unique('Usuarios')
  await page.getByRole('textbox', { name: 'Nombre', exact: true }).fill(name)
  await page.getByRole('combobox', { name: 'Conexión' }).click()
  await page.getByRole('option', { name: connection }).click()

  // Editor real (CodeMirror): se escribe con el teclado.
  const editor = page.getByRole('textbox', { name: 'Sentencia SQL' })
  await editor.click()
  await page.keyboard.type('SELECT username, display_name FROM app_user WHERE username = :usuario')
  await page.keyboard.press('Escape') // cierra el autocompletado si está abierto

  await page.getByRole('button', { name: 'Validar' }).click()
  await expect(page.getByText('Parámetros sin declarar: usuario')).toBeVisible()
  await page.getByRole('button', { name: 'Declarar los que faltan' }).click()
  await expect(page.getByText('SQL válido')).toBeVisible()

  await page.getByRole('textbox', { name: 'usuario' }).fill(ADMIN_USER)
  await page.getByRole('button', { name: 'Vista previa' }).click()
  const resultado = page.getByRole('table', { name: 'Vista previa' })
  await expect(resultado.getByRole('cell', { name: ADMIN_USER, exact: true })).toBeVisible()
  await expect(page.getByText('1 fila')).toBeVisible()

  await page.getByRole('tab', { name: 'Columnas (2)' }).click()
  await page.getByRole('textbox', { name: 'Etiqueta: display_name' }).fill('Nombre visible')

  await page.getByRole('button', { name: 'Guardar' }).click()
  await expect(page).toHaveURL(/\/consultas\/\d+$/)
  await expect(page.getByRole('heading', { name })).toBeVisible()

  // La validación del servidor rechaza escrituras aunque se escriban en el editor.
  await editor.click()
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.type('DELETE FROM app_user')
  await page.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByText('Solo se admiten consultas SELECT (o WITH … SELECT)')).toBeVisible()

  await page.goto('/consultas')
  const fila = page.getByRole('row').filter({ hasText: name })
  await expect(fila.getByText(connection)).toBeVisible()
})
