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
