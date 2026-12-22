import { expect, test } from '@playwright/test'
import { unique } from './support'

test('el administrador crea, busca y edita un usuario', async ({ page }) => {
  const username = unique('marta')
  await page.goto('/admin/usuarios')

  await page.getByRole('button', { name: 'Nuevo usuario' }).click()
  const crear = page.getByRole('dialog', { name: 'Nuevo usuario' })
  await crear.getByLabel('Usuario', { exact: true }).fill(username)
  await crear.getByLabel('Nombre').fill('Marta Ruiz')
  await crear.getByLabel('Correo electrónico').fill('marta@example.org')
  await crear.getByLabel('Contraseña inicial').fill('corta')
  await crear.getByRole('button', { name: 'Guardar' }).click()
  await expect(crear.getByText('Debe tener al menos 12 caracteres.')).toBeVisible()

  await crear.getByLabel('Contraseña inicial').fill('Inicial-Marta-2026')
  await crear.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByText('Usuario creado')).toBeVisible()

  await page.getByLabel('Buscar por usuario o nombre').fill(username)
  const fila = page.getByRole('row', { name: new RegExp(username) })
  await expect(fila).toContainText('Marta Ruiz')
  await expect(page.getByRole('row')).toHaveCount(2) // cabecera + resultado

  await fila.getByRole('button', { name: `Acciones: ${username}` }).click()
  await page.getByRole('menuitem', { name: 'Editar usuario' }).click()
  const editar = page.getByRole('dialog', { name: 'Editar usuario' })
  await editar.getByLabel('Nombre').fill('Marta Ruiz López')
  await editar.getByLabel('Activo').uncheck()
  await editar.getByRole('button', { name: 'Guardar' }).click()

  await expect(fila).toContainText('Marta Ruiz López')
  await expect(fila).toContainText('Inactivo')
})
