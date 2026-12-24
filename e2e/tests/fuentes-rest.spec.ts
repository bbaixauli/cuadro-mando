import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

// La fuente REST es el servidor simulado del stack de pruebas (e2e/fake-llm/server.py):
// GET /rest/ventas, paginado con page/size y protegido con «Bearer e2e-token».
const BASE_URL = 'http://fake-llm:4000/rest/'

async function choose(page: import('@playwright/test').Page, label: string, option: string) {
  await page.getByRole('dialog').getByRole('combobox', { name: label }).click()
  await page.getByRole('option', { name: option, exact: true }).click()
}

test('da de alta una fuente REST y consulta sus datos paginados', async ({ page, baseURL }) => {
  const servidor = unique('Ventas REST')
  await page.goto('/admin/conexiones')
  await page.getByRole('tab', { name: 'Servidores' }).click()
  await page.getByRole('button', { name: 'Nuevo servidor' }).click()
  const dialogoServidor = page.getByRole('dialog', { name: 'Nuevo servidor' })
  await dialogoServidor.getByLabel('Nombre').fill(servidor)
  await choose(page, 'Motor', 'Servicio REST')
  await dialogoServidor.getByRole('textbox', { name: 'URL base' }).fill(BASE_URL)
  await choose(page, 'Autenticación', 'Token (Bearer)')
  await dialogoServidor
    .getByRole('textbox', { name: 'Ruta de prueba' })
    .fill('ventas?page=1&size=1')
  // Sin credencial todavía: la fuente responde y pide credenciales (aviso, no error).
  await dialogoServidor.getByRole('button', { name: 'Probar servidor' }).click()
  await expect(dialogoServidor.getByText(/La fuente responde .* y pide credenciales/)).toBeVisible()
  await dialogoServidor.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByRole('row', { name: new RegExp(servidor) })).toContainText(BASE_URL)

  const api = await adminApi(baseURL!, ADMIN_STATE)
  const credencial = await (
    await api.post('/api/v1/db-credentials', {
      data: { name: unique('Token REST'), username: 'e2e', password: 'e2e-token' },
    })
  ).json()
  await api.dispose()

  const conexion = unique('Ventas por API')
  await page.getByRole('tab', { name: 'Conexiones' }).click()
  await page.getByRole('button', { name: 'Nueva conexión' }).click()
  const dialogoConexion = page.getByRole('dialog', { name: 'Nueva conexión' })
  await dialogoConexion.getByLabel('Nombre').fill(conexion)
  await choose(page, 'Servidor', `${servidor} (Servicio REST)`)
  await choose(page, 'Credencial', `${credencial.name} (e2e)`)
  await dialogoConexion.getByRole('button', { name: 'Probar conexión' }).click()
  await expect(dialogoConexion.getByText(/Conexión correcta/)).toBeVisible()
  await dialogoConexion.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByRole('row', { name: new RegExp(conexion) })).toBeVisible()

  await page.goto('/consultas/nueva')
  const nombre = unique('Ventas del año')
  await page.getByRole('textbox', { name: 'Nombre', exact: true }).fill(nombre)
  await page.getByRole('combobox', { name: 'Conexión' }).click()
  await page.getByRole('option', { name: conexion }).click()
  await expect(page.getByRole('tab', { name: 'Petición' })).toBeVisible()
  await expect(page.getByText('Cómo se escribe la petición')).toBeVisible()

  // Sustituye la plantilla (insertText no dispara el cierre automático de llaves).
  const editor = page.getByRole('textbox', { name: 'Petición a la fuente REST (JSON)' })
  await expect(editor).toContainText('"records_path"')
  await editor.click()
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.insertText(
    JSON.stringify({
      path: 'ventas',
      query: { anio: '{anio}' },
      records_path: 'data',
      pagination: { type: 'page', size_param: 'size', page_size: 2 },
    }),
  )
  await page.getByRole('button', { name: 'Validar' }).click()
  await expect(page.getByText('Parámetros sin declarar: anio')).toBeVisible()
  await page.getByRole('button', { name: 'Declarar los que faltan' }).click()
  await expect(page.getByText('Petición válida')).toBeVisible()

  // Tres filas de 2026 en dos páginas de dos.
  await page.getByRole('textbox', { name: 'anio' }).fill('2026')
  await page.getByRole('button', { name: 'Vista previa' }).click()
  const resultado = page.getByRole('table', { name: 'Vista previa' })
  await expect(resultado.getByRole('cell', { name: 'Castellón', exact: true })).toBeVisible()
  await expect(page.getByText('3 filas')).toBeVisible()
  await page.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByRole('heading', { name: nombre })).toBeVisible()
})
