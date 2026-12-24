import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, createStackConnection, unique } from './support'

test('cruza una consulta con una tabla interna, lo previsualiza y lee sus datos', async ({
  page,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const numeros = unique('Números')
  const query = await (
    await api.post('/api/v1/queries', {
      data: {
        name: numeros,
        connection_id: connection.id,
        sql: 'SELECT n, n % 2 AS par FROM generate_series(1, 6) AS n',
      },
    })
  ).json()
  expect((await api.post(`/api/v1/queries/${query.id}/run`)).status()).toBe(202)
  await expect
    .poll(
      async () => (await (await api.get(`/api/v1/queries/${query.id}/runs`)).json())[0].status,
      { timeout: 30_000 },
    )
    .toBe('success')
  const paridad = unique('Paridad')
  const tabla = await (
    await api.post('/api/v1/tables', {
      data: {
        name: paridad,
        columns: [
          { name: 'par', type: 'integer' },
          { name: 'nombre', required: true },
        ],
        key_columns: ['par'],
      },
    })
  ).json()
  const carga = await api.post(`/api/v1/tables/${tabla.id}/load`, {
    data: { rows: [{ par: 0, nombre: 'Par' }] },
  })
  expect(carga.status(), await carga.text()).toBe(200)
  await api.dispose()

  await page.goto('/combinados')
  await page.getByRole('link', { name: 'Nuevo dataset combinado' }).click()
  const nombre = unique('Números con paridad')
  await page.getByRole('textbox', { name: 'Nombre', exact: true }).fill(nombre)
  await page.getByRole('combobox', { name: 'Datos del componente 1' }).click()
  await page.getByRole('option', { name: numeros }).click()
  await page.getByRole('combobox', { name: 'Datos del componente 2' }).click()
  await page.getByRole('option', { name: paridad }).click()
  await page.getByRole('button', { name: 'Añadir condición' }).click()
  await page
    .getByRole('combobox', { name: 'Columna anterior de la condición 1 del componente 2' })
    .click()
  await page.getByRole('option', { name: 'par', exact: true }).click()
  await page.getByRole('combobox', { name: 'Columna de la condición 1 del componente 2' }).click()
  await page.getByRole('option', { name: 'par', exact: true }).click()

  // La columna «par» de la tabla choca con la de la consulta: se le pone el alias delante.
  const alias = await page.getByRole('textbox', { name: 'Alias del componente 2' }).inputValue()
  await expect(
    page.getByRole('textbox', { name: `Nombre de ${alias}.par en el resultado` }),
  ).toHaveValue(`${alias}_par`)

  await page.getByRole('button', { name: 'Vista previa' }).click()
  const vista = page.getByRole('table', { name: 'Vista previa' })
  await expect(vista.getByRole('row')).toHaveCount(7) // cabecera + 6 (cruce con todas las filas)
  await expect(vista.getByRole('cell', { name: 'Par', exact: true })).toHaveCount(3)

  // El radio del SegmentedControl está oculto: se pulsa su etiqueta.
  await page.getByText('Solo las que coinciden', { exact: true }).click()
  await expect(page.getByRole('radio', { name: 'Solo las que coinciden' })).toBeChecked()
  await page.getByRole('button', { name: 'Crear', exact: true }).click()
  await expect(page.getByText('Dataset combinado creado')).toBeVisible()
  await expect(page.getByRole('heading', { name: nombre })).toBeVisible()

  const datos = page.getByRole('table', { name: 'Datos' })
  await expect(datos.getByRole('row')).toHaveCount(4) // cabecera + los 3 pares
  await expect(datos.getByRole('columnheader', { name: 'nombre' })).toBeVisible()

  await page.goto('/combinados')
  const fila = page.getByRole('row').filter({ hasText: nombre })
  await expect(fila).toContainText(`${numeros} · ${paridad}`)
})
