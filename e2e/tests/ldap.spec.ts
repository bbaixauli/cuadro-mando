import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, unique } from './support'

// Requiere el directorio de ejemplo (deploy/tests/compose.ldap.yaml), que incluye make test-compose.
test('un usuario LDAP entra, se da de alta y recibe el rol de su grupo anidado', async ({
  browser,
  page,
  baseURL,
  request,
}) => {
  const info = (await (await request.get('/api/v1/info')).json()) as { ldap_enabled: boolean }
  test.skip(!info.ldap_enabled, 'LDAP no está activado en este entorno')

  const roleName = unique('Direccion')
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const role = await api.post('/api/v1/roles', {
    data: { name: roleName, permissions: ['audit.view'], ldap_groups: ['direccion'] },
  })
  expect(role.status(), await role.text()).toBe(201)
  const roleId = ((await role.json()) as { id: number }).id

  // ana pertenece a «comerciales», que es miembro de «direccion»
  const context = await browser.newContext({ storageState: ANONYMOUS })
  const ana = await context.newPage()
  await ana.goto('/login')
  await ana.getByLabel('Usuario', { exact: true }).fill('ana')
  await ana.getByLabel('Contraseña', { exact: true }).fill('ana-pass')
  await ana.getByRole('button', { name: 'Entrar' }).click()
  await expect(ana).toHaveURL('/')
  await expect(ana.getByRole('button', { name: 'Menú de usuario' })).toContainText('Ana García')
  await context.close()

  // El administrador la ve como usuaria LDAP con el rol y sus atributos
  await page.goto('/admin/usuarios')
  await page.getByLabel('Buscar por usuario o nombre').fill('ana')
  const fila = page.getByRole('row', { name: /Ana García/ })
  await expect(fila).toContainText('LDAP')
  await expect(fila).toContainText(roleName)
  await fila.getByRole('button', { name: 'Acciones: ana' }).click()
  await page.getByRole('menuitem', { name: 'Editar usuario' }).click()
  const editar = page.getByRole('dialog', { name: 'Editar usuario' })
  await expect(editar.getByLabel('Nombre')).toBeDisabled()
  await expect(editar).toContainText('departmentNumber: VENTAS')

  expect((await api.delete(`/api/v1/roles/${roleId}`)).status()).toBe(204)
  await api.dispose()
})

test('probar LDAP muestra los pasos, los grupos y los roles de un usuario', async ({
  page,
  request,
}) => {
  const info = (await (await request.get('/api/v1/info')).json()) as { ldap_enabled: boolean }
  test.skip(!info.ldap_enabled, 'LDAP no está activado en este entorno')

  await page.goto('/admin/usuarios')
  await page.getByRole('button', { name: 'Probar LDAP' }).click()
  const dialogo = page.getByRole('dialog', { name: 'Probar LDAP' })

  // Contraseña incorrecta: falla ese paso, no la conexión con el directorio.
  await dialogo.getByLabel('Usuario', { exact: true }).fill('ana')
  await dialogo.getByLabel('Contraseña', { exact: true }).fill('mala')
  await dialogo.getByRole('button', { name: 'Probar', exact: true }).click()
  await expect(dialogo.getByRole('alert')).toContainText('LDAP no funciona como se espera')
  await expect(dialogo.locator('li[data-step="ldap"]')).toHaveAttribute('data-status', 'ok')
  await expect(dialogo.locator('li[data-step="password"]')).toHaveAttribute('data-status', 'failed')

  await dialogo.getByLabel('Contraseña', { exact: true }).fill('ana-pass')
  await dialogo.getByRole('button', { name: 'Probar', exact: true }).click()
  await expect(dialogo.getByText(/LDAP funciona/)).toBeVisible()
  const usuario = dialogo.getByRole('table', { name: 'Usuario en el directorio' })
  await expect(usuario).toContainText('uid=ana')
  await expect(usuario).toContainText('direccion')
})
