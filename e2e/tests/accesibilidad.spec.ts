import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { ADMIN_STATE, ANONYMOUS, adminApi, createStackConnection, unique } from './support'

/**
 * Accesibilidad automática (manual de estilos 5.4 y 8.6): axe-core con las reglas de WCAG 2.1 A
 * y AA en las pantallas principales, en modo claro y oscuro. Falla con incidencias graves
 * («serious») o críticas («critical»).
 */

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']

async function expectAccessible(page: Page, screen: string) {
  // Tras pintar: animaciones de Mantine y cargas de datos.
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(300)
  const result = await new AxeBuilder({ page }).withTags(WCAG).analyze()
  const graves = result.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => ({
      regla: v.id,
      impacto: v.impact,
      descripcion: v.help,
      nodos: v.nodes.slice(0, 5).map((n) => `${n.html.slice(0, 160)} → ${n.failureSummary}`),
    }))
  expect(graves, `${screen}: ${JSON.stringify(graves, null, 2)}`).toEqual([])
}

const PANTALLAS: [string, string, RegExp | string][] = [
  ['/', 'inicio', 'Inicio'],
  ['/cuadros', 'cuadros', 'Cuadros de mando'],
  ['/consultas', 'consultas', 'Consultas'],
  ['/tablas', 'tablas', 'Tablas internas'],
  ['/combinados', 'combinados', /Datos combinados|Datasets combinados/],
  ['/tokens', 'tokens', /Tokens/],
  ['/exportaciones', 'exportaciones', 'Mis exportaciones'],
  ['/admin/usuarios', 'usuarios', 'Usuarios'],
  ['/admin/roles', 'roles', /Roles/],
  ['/admin/conexiones', 'conexiones', 'Conexiones'],
  ['/admin/auditoria', 'auditoría', /Auditoría/],
  ['/admin/estado', 'estado', /Estado del sistema/],
]

for (const scheme of ['light', 'dark'] as const) {
  test.describe(`modo ${scheme === 'light' ? 'claro' : 'oscuro'}`, () => {
    test.use({ colorScheme: scheme })

    test('pantallas principales', async ({ page }) => {
      for (const [ruta, nombre, titulo] of PANTALLAS) {
        await page.goto(ruta)
        await expect(page.getByRole('heading', { level: 1, name: titulo })).toBeVisible()
        await expectAccessible(page, nombre)
      }
    })

    test('editor de consultas con vista previa', async ({ page, baseURL }) => {
      const api = await adminApi(baseURL!, ADMIN_STATE)
      const connection = await createStackConnection(api)
      const name = unique('Accesible')
      const created = await api.post('/api/v1/queries', {
        data: {
          name,
          connection_id: connection.id,
          sql: 'SELECT username, display_name FROM app_user WHERE username = :usuario',
          parameters: [{ name: 'usuario', type: 'string', required: true, default: 'admin' }],
        },
      })
      const query = await created.json()
      await api.dispose()

      await page.goto(`/consultas/${query.id}`)
      await expect(page.getByRole('heading', { level: 1, name })).toBeVisible()
      await page.getByRole('button', { name: 'Vista previa' }).click()
      await expect(page.getByRole('table', { name: 'Vista previa' })).toBeVisible()
      await expectAccessible(page, 'editor de consultas')
    })

    test.describe('sin sesión', () => {
      test.use({ storageState: ANONYMOUS })

      test('pantalla de acceso con un error', async ({ page }) => {
        await page.goto('/login')
        await page.getByRole('button', { name: 'Entrar' }).click()
        await expect(page.getByText('Obligatorio').first()).toBeVisible()
        await expectAccessible(page, 'acceso')
      })
    })
  })
}
