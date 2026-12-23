import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

test('crea un cuadro de mando, le da una especificación y lo publica y duplica', async ({
  page,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: unique('Ventas'),
        columns: [
          { name: 'id', type: 'integer' },
          { name: 'provincia', label: 'Provincia' },
          { name: 'importe', type: 'number' },
        ],
        key_columns: ['id'],
      },
    })
  ).json()
  await admin.post(`/api/v1/tables/${tabla.id}/load`, {
    data: {
      rows: [
        { id: 1, provincia: 'Valencia', importe: 100 },
        { id: 2, provincia: 'Valencia', importe: 50 },
        { id: 3, provincia: 'Alicante', importe: 30 },
      ],
    },
  })

  const nombre = unique('Comercial')
  await page.goto('/cuadros')
  await page.getByRole('button', { name: 'Nuevo cuadro de mando' }).click()
  const dialogo = page.getByRole('dialog', { name: 'Nuevo cuadro de mando' })
  await dialogo.getByRole('textbox', { name: 'Nombre' }).fill(nombre)
  await dialogo.getByRole('button', { name: 'Crear' }).click()
  await expect(page.getByRole('heading', { name: nombre })).toBeVisible()
  await expect(page.getByText('El cuadro de mando aún no tiene componentes.')).toBeVisible()

  // La especificación se guarda por la API (el editor visual llega después).
  const id = Number(page.url().split('/').pop())
  const guardado = await admin.put(`/api/v1/dashboards/${id}`, {
    data: {
      name: nombre,
      revision: 1,
      spec: {
        components: [
          {
            id: 'por-provincia',
            type: 'bar',
            title: 'Importe por provincia',
            position: { x: 0, y: 0, w: 6, h: 4 },
            data: {
              dataset_id: tabla.dataset_id,
              dimensions: ['provincia'],
              measures: [{ func: 'sum', column: 'importe', label: 'Importe' }],
              sort: [{ column: 'm0', desc: true }],
            },
          },
        ],
      },
    },
  })
  expect(guardado.status()).toBe(200)
  await admin.dispose()

  await page.reload()
  const tarjeta = page.getByLabel('Importe por provincia')
  await expect(tarjeta.getByRole('cell', { name: 'Valencia' })).toBeVisible()
  await expect(tarjeta.getByRole('cell', { name: '150' })).toBeVisible()

  await page.getByRole('button', { name: 'Publicar' }).click()
  await expect(page.getByRole('button', { name: 'Publicar' })).toBeHidden()

  await page.goto('/cuadros')
  const fila = page.getByRole('row').filter({ hasText: nombre })
  await expect(fila.getByText('Publicado')).toBeVisible()
  await fila.getByRole('button', { name: `Acciones de ${nombre}` }).click()
  await page.getByRole('menuitem', { name: 'Duplicar' }).click()
  const duplicar = page.getByRole('dialog', { name: `Duplicar «${nombre}»` })
  await duplicar.getByRole('textbox', { name: 'Nombre' }).fill(`${nombre} (copia)`)
  await duplicar.getByRole('button', { name: 'Duplicar' }).click()
  await expect(page.getByRole('heading', { name: `${nombre} (copia)` })).toBeVisible()
  await expect(page.getByText('Borrador')).toBeVisible()
  await expect(
    page.getByLabel('Importe por provincia').getByRole('cell', { name: 'Alicante' }),
  ).toBeVisible()
})
