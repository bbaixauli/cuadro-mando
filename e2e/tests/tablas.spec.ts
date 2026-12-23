import { expect, test } from '@playwright/test'
import { unique } from './support'

test('crea una tabla interna, edita filas e importa un CSV', async ({ page }) => {
  const nombre = unique('Oficinas')
  await page.goto('/tablas')
  await page.getByRole('button', { name: 'Nueva tabla' }).click()
  const dialogo = page.getByRole('dialog', { name: 'Nueva tabla' })
  await dialogo.getByRole('textbox', { name: 'Nombre', exact: true }).fill(nombre)
  await dialogo.getByRole('textbox', { name: 'Etiqueta de la columna 1' }).fill('Código')
  await dialogo.getByRole('button', { name: 'Añadir columna' }).click()
  await dialogo.getByRole('textbox', { name: 'Nombre de la columna 2' }).fill('nombre')
  await dialogo.getByRole('checkbox', { name: 'Columna 2 obligatoria' }).check()
  await dialogo.getByRole('button', { name: 'Añadir columna' }).click()
  await dialogo.getByRole('textbox', { name: 'Nombre de la columna 3' }).fill('plazas')
  await dialogo.getByRole('combobox', { name: 'Tipo de la columna 3' }).click()
  await page.getByRole('option', { name: 'Entero' }).click()
  await dialogo.getByRole('button', { name: 'Crear tabla' }).click()

  await expect(page.getByRole('heading', { name: nombre })).toBeVisible()
  const rejilla = page.getByRole('table', { name: 'Filas de la tabla' })

  // Alta en la rejilla, con validación de la clave.
  await page.getByRole('button', { name: 'Añadir fila' }).click()
  await rejilla.getByRole('textbox', { name: 'Código de la fila nueva' }).fill('V1')
  await rejilla.getByRole('textbox', { name: 'nombre de la fila nueva' }).fill('Valencia')
  await rejilla.getByRole('textbox', { name: 'plazas de la fila nueva' }).fill('10')
  await rejilla.getByRole('button', { name: 'Guardar la fila' }).click()
  await expect(rejilla.getByRole('cell', { name: 'Valencia' })).toBeVisible()

  await page.getByRole('button', { name: 'Añadir fila' }).click()
  await rejilla.getByRole('textbox', { name: 'Código de la fila nueva' }).fill('V1')
  await rejilla.getByRole('textbox', { name: 'nombre de la fila nueva' }).fill('Repetida')
  await rejilla.getByRole('button', { name: 'Guardar la fila' }).click()
  await expect(page.getByText('Ya existe una fila con esa clave')).toBeVisible()
  await rejilla.getByRole('button', { name: 'Cancelar' }).click()

  // Importación con errores: no cambia nada y dice en qué línea.
  await page.getByRole('button', { name: 'Importar' }).click()
  const importar = page.getByRole('dialog', { name: 'Importar filas' })
  await importar.locator('input[type=file]').setInputFiles({
    name: 'oficinas.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('Código;nombre;plazas\nA1;Alicante;muchas\n'),
  })
  await importar.getByRole('button', { name: 'Importar' }).click()
  const errores = importar.getByRole('table', { name: 'Errores (línea del fichero y problema):' })
  await expect(errores.getByRole('cell', { name: 'plazas: no es un número entero' })).toBeVisible()

  // Importación correcta: añade una y actualiza otra.
  await importar.locator('input[type=file]').setInputFiles({
    name: 'oficinas.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('Código;nombre;plazas\nA1;Alicante;5\nV1;Valencia centro;12\n'),
  })
  await importar.getByRole('button', { name: 'Importar' }).click()
  await expect(
    page.getByText('Importación correcta: 1 nuevas, 1 actualizadas, 0 borradas.'),
  ).toBeVisible()
  await expect(rejilla.getByRole('row')).toHaveCount(3)
  await expect(rejilla.getByRole('cell', { name: 'Valencia centro' })).toBeVisible()

  // Disponible como dataset: se descarga en CSV con los datos publicados.
  const descarga = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Descargar' }).click()
  await page.getByRole('menuitem', { name: 'CSV', exact: true }).click()
  const fichero = await descarga
  const contenido = await (await fichero.createReadStream()).toArray()
  const texto = Buffer.concat(contenido).toString('utf8')
  expect(texto).toContain('Valencia centro')
  expect(texto).toContain('Alicante')

  await page.goto('/tablas')
  await expect(
    page
      .getByRole('link', { name: nombre })
      .locator('xpath=ancestor::tr')
      .getByRole('cell', { name: '2', exact: true }),
  ).toBeVisible()
})
