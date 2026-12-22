import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, unique } from './support'

test('el administrador crea un rol, lo asigna y el usuario ve solo lo permitido', async ({
  page,
  browser,
  baseURL,
}) => {
  const roleName = unique('Gestores')
  const username = unique('gestor')
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const created = await api.post('/api/v1/users', {
    data: {
      username,
      display_name: 'Gestor E2E',
      password: 'Gestor-E2E-Clave-2026',
      must_change_password: false,
    },
  })
  expect(created.status(), await created.text()).toBe(201)
  await api.dispose()

  // Crear el rol
  await page.goto('/admin/roles')
  await page.getByRole('button', { name: 'Nuevo rol' }).click()
  const crear = page.getByRole('dialog', { name: 'Nuevo rol' })
  await crear.getByLabel('Nombre').fill(roleName)
  await crear.getByLabel('Descripción').fill('Administran usuarios')
  await crear.getByLabel('Gestionar usuarios').check()
  await crear.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByText('Rol creado')).toBeVisible()
  const filaRol = page.getByRole('row', { name: new RegExp(roleName) })
  await expect(filaRol).toContainText('Gestionar usuarios')

  // Asignarlo al usuario
  await page.goto('/admin/usuarios')
  await page.getByLabel('Buscar por usuario o nombre').fill(username)
  const filaUsuario = page.getByRole('row', { name: new RegExp(username) })
  await filaUsuario.getByRole('button', { name: `Acciones: ${username}` }).click()
  await page.getByRole('menuitem', { name: 'Editar usuario' }).click()
  const editar = page.getByRole('dialog', { name: 'Editar usuario' })
  await editar.getByRole('combobox', { name: 'Roles' }).click()
  await page.getByRole('option', { name: roleName }).click()
  // El desplegable sigue abierto tras elegir y puede tapar el botón Guardar.
  await editar.getByRole('heading', { name: 'Editar usuario' }).click()
  await expect(page.getByRole('listbox', { name: 'Roles' })).toBeHidden()
  await editar.getByRole('button', { name: 'Guardar' }).click()
  await expect(filaUsuario).toContainText(roleName)

  // El usuario ve la gestión de usuarios, pero no la de roles
  const context = await browser.newContext({ storageState: ANONYMOUS })
  const gestor = await context.newPage()
  await gestor.goto('/login')
  await gestor.getByLabel('Usuario', { exact: true }).fill(username)
  await gestor.getByLabel('Contraseña', { exact: true }).fill('Gestor-E2E-Clave-2026')
  await gestor.getByRole('button', { name: 'Entrar' }).click()
  const menu = gestor.getByRole('navigation', { name: 'Menú principal' })
  await expect(menu.getByRole('link', { name: 'Usuarios' })).toBeVisible()
  await expect(menu.getByRole('link', { name: 'Roles' })).toHaveCount(0)
  await gestor.goto('/admin/roles')
  await expect(gestor).toHaveURL('/')
  await context.close()

  // Borrar el rol
  await page.goto('/admin/roles')
  await filaRol.getByRole('button', { name: `Acciones: ${roleName}` }).click()
  await page.getByRole('menuitem', { name: 'Borrar rol' }).click()
  const borrar = page.getByRole('dialog', { name: 'Borrar rol' })
  await expect(borrar).toContainText('Se quitará a 1 usuario(s)')
  await borrar.getByRole('button', { name: 'Borrar' }).click()
  await expect(page.getByText('Rol borrado')).toBeVisible()
  await expect(filaRol).toHaveCount(0)
})
