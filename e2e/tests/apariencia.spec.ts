import { expect, test } from '@playwright/test'
import { ADMIN_STATE, ANONYMOUS, adminApi, expectAccessible } from './support'

/**
 * Administración → Apariencia (#96): colores, cabecera, logotipo y aviso de acceso, aplicados a
 * toda la aplicación. La apariencia es global y las pruebas corren en paralelo: no se cambian el
 * nombre ni la organización (otras pruebas comprueban el título de la pestaña), solo valores con
 * contraste suficiente, y al final se restaura todo.
 */

const MORADO = '#5c068c'
const LOGO = Buffer.from(
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 40"><rect width="80" height="40" fill="#ffffff"/></svg>',
)
const AVISO = 'Acceso reservado al personal autorizado.'

test('configura la apariencia y se aplica en toda la aplicación', async ({
  page,
  browser,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  try {
    await page.goto('/admin/apariencia')
    await expect(page.getByRole('heading', { level: 1, name: 'Apariencia' })).toBeVisible()

    // Un color de texto sin contraste se avisa antes de guardar.
    const texto = page.getByLabel('Texto', { exact: true })
    await texto.fill('#bbbbbb')
    await expect(page.getByRole('alert').getByText(/«Texto» sobre «Fondo»/)).toBeVisible()
    await texto.fill('#212529')
    await expect(page.getByText('Contraste insuficiente (WCAG 2.1 AA)')).toHaveCount(0)

    await page.getByLabel('Marca', { exact: true }).fill(MORADO)
    await page.getByText('Color de marca', { exact: true }).click()
    await page.getByLabel(/^Aviso en la pantalla de acceso/).fill(AVISO)

    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: 'Subir Logotipo para fondo de color' }).click()
    await (await chooser).setFiles({ name: 'logo.svg', mimeType: 'image/svg+xml', buffer: LOGO })
    await expect(page.getByText('Imagen guardada')).toBeVisible()
    await expect(page.getByRole('img', { name: 'Logotipo para fondo de color' })).toBeVisible()

    await page.getByRole('button', { name: 'Guardar', exact: true }).click()
    await expect(page.getByText('Apariencia guardada')).toBeVisible()

    // Cabecera de color de marca con el logotipo en negativo, también al recargar.
    await page.goto('/')
    const header = page.locator('header')
    await expect(header).toHaveAttribute('data-brand', 'true')
    await expect(header).toHaveCSS('background-color', 'rgb(92, 6, 140)')
    await expect(header.getByRole('img', { name: 'Cuadro de mando' })).toBeVisible()
    await expectAccessible(page, 'inicio con la marca')

    await page.goto('/admin/apariencia')
    await expect(page.getByLabel('Marca', { exact: true })).toHaveValue(MORADO)
    // El color principal de los botones es la marca nueva.
    await expect(page.getByRole('button', { name: 'Guardar', exact: true })).toHaveCSS(
      'background-color',
      'rgb(92, 6, 140)',
    )
    await expectAccessible(page, 'apariencia')

    const anonimo = await browser.newContext({ storageState: ANONYMOUS })
    const login = await anonimo.newPage()
    await login.goto('/login')
    await expect(login.getByText(AVISO)).toBeVisible()
    await expectAccessible(login, 'acceso con aviso')
    await anonimo.close()
  } finally {
    await api.delete('/api/v1/appearance/images/logo_dark')
    await api.delete('/api/v1/appearance')
    await api.dispose()
  }
})
