import { expect, type Page, test } from '@playwright/test'
import { unique } from './support'

/** Elige una opción de un Select de Mantine dentro de un diálogo. */
async function choose(page: Page, label: string, option: string | RegExp) {
  await page.getByRole('dialog').getByRole('combobox', { name: label }).click()
  await page.getByRole('option', { name: option }).click()
}

test('alta de servidor, credencial y conexión, y prueba contra PostgreSQL', async ({ page }) => {
  // La «fuente de datos» es el PostgreSQL del propio stack (servicio postgres).
  const servidor = unique('PG del stack')
  const credencial = unique('Lectura')
  const conexion = unique('Conexión E2E')

  await page.goto('/')
  await page.getByRole('link', { name: 'Conexiones' }).click()
  await expect(page).toHaveURL('/admin/conexiones')

  await page.getByRole('tab', { name: 'Servidores' }).click()
  await page.getByRole('button', { name: 'Nuevo servidor' }).click()
  const dialogoServidor = page.getByRole('dialog', { name: 'Nuevo servidor' })
  await dialogoServidor.getByLabel('Nombre').fill(servidor)
  await dialogoServidor.getByLabel('Host').fill('postgres')
  await dialogoServidor.getByLabel('Base de datos').fill('cuadro_mando')
  // Antes de guardar se comprueba que el host responde y que es un PostgreSQL.
  await dialogoServidor.getByRole('button', { name: 'Probar servidor' }).click()
  await expect(dialogoServidor.getByText(/El servidor responde/)).toBeVisible()
  await expect(dialogoServidor.locator('li[data-step="protocol"]')).toHaveAttribute(
    'data-status',
    'ok',
  )
  await dialogoServidor.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByRole('row', { name: new RegExp(servidor) })).toContainText(
    'postgres:5432/cuadro_mando',
  )

  await page.getByRole('tab', { name: 'Credenciales' }).click()
  await page.getByRole('button', { name: 'Nueva credencial' }).click()
  const dialogoCredencial = page.getByRole('dialog', { name: 'Nueva credencial' })
  await dialogoCredencial.getByLabel('Nombre').fill(credencial)
  await dialogoCredencial.getByRole('textbox', { name: 'Usuario' }).fill('cuadro_mando')
  await dialogoCredencial.getByLabel('Contraseña', { exact: true }).fill('cuadro_mando')
  await dialogoCredencial.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByRole('row', { name: new RegExp(credencial) })).toBeVisible()

  await page.getByRole('tab', { name: 'Conexiones' }).click()
  await page.getByRole('button', { name: 'Nueva conexión' }).click()
  const dialogoConexion = page.getByRole('dialog', { name: 'Nueva conexión' })
  await dialogoConexion.getByLabel('Nombre').fill(conexion)
  await choose(page, 'Servidor', new RegExp(servidor))
  await choose(page, 'Credencial', new RegExp(credencial))
  await dialogoConexion.getByLabel('Esquema por defecto').fill('public')
  await dialogoConexion.getByRole('button', { name: 'Probar conexión' }).click()
  await expect(dialogoConexion.getByText(/Conexión correcta/)).toBeVisible()
  await expect(dialogoConexion.getByText(/PostgreSQL/).first()).toBeVisible()
  await dialogoConexion.getByRole('button', { name: 'Guardar' }).click()

  const fila = page.getByRole('row', { name: new RegExp(conexion) })
  await expect(fila).toContainText('Activa')
  await fila.getByRole('button', { name: `Acciones: ${conexion}` }).click()
  await page.getByRole('menuitem', { name: 'Probar conexión' }).click()
  await expect(page.getByRole('dialog').getByText(/Conexión correcta/)).toBeVisible()
  await page.getByRole('button', { name: 'Hecho' }).click()

  // Con una contraseña incorrecta la prueba informa del error del servidor.
  await page.getByRole('tab', { name: 'Credenciales' }).click()
  await page.getByRole('button', { name: `Acciones: ${credencial}` }).click()
  await page.getByRole('menuitem', { name: 'Editar' }).click()
  const editar = page.getByRole('dialog', { name: 'Editar credencial' })
  await editar.getByLabel('Contraseña').fill('incorrecta')
  await editar.getByRole('button', { name: 'Guardar' }).click()
  await expect(editar).toBeHidden()
  await page.getByRole('tab', { name: 'Conexiones' }).click()
  await fila.getByRole('button', { name: `Acciones: ${conexion}` }).click()
  await page.getByRole('menuitem', { name: 'Probar conexión' }).click()
  const prueba = page.getByRole('dialog')
  await expect(prueba.getByRole('alert')).toContainText('No se puede conectar')
  // El paso que falla es la autenticación, no la red, y trae su pista.
  await expect(prueba.locator('li[data-step="tcp"]')).toHaveAttribute('data-status', 'ok')
  await expect(prueba.locator('li[data-step="auth"]')).toHaveAttribute('data-status', 'failed')
})

test('probar un servidor sin servicio en el puerto explica la causa', async ({ page }) => {
  await page.goto('/admin/conexiones')
  await page.getByRole('tab', { name: 'Servidores' }).click()
  await page.getByRole('button', { name: 'Nuevo servidor' }).click()
  const dialogo = page.getByRole('dialog', { name: 'Nuevo servidor' })
  await dialogo.getByLabel('Host').fill('postgres')
  await dialogo.getByLabel('Puerto').fill('5433')
  await dialogo.getByLabel('Base de datos').fill('cuadro_mando')
  await dialogo.getByRole('button', { name: 'Probar servidor' }).click()

  await expect(dialogo.getByRole('alert')).toContainText('El servidor no responde como se espera')
  const tcp = dialogo.locator('li[data-step="tcp"]')
  await expect(tcp).toHaveAttribute('data-status', 'failed')
  await expect(tcp).toContainText('Conexión rechazada')
  await expect(dialogo.locator('li[data-step="protocol"]')).toHaveAttribute(
    'data-status',
    'skipped',
  )
})
