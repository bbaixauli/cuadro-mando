import { expect, request as playwrightRequest, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, createStackConnection, expectAccessible, unique } from './support'

/** API de Mailpit, el servidor de correo del stack de pruebas (deploy/tests/compose.e2e.yaml). */
const MAILPIT = process.env.E2E_MAILPIT_URL ?? 'http://localhost:18025'

interface MailpitSummary {
  ID: string
  Subject: string
  To: { Address: string }[]
}

/** Carpeta de red del stack de pruebas (servicio «samba» de deploy/tests/compose.e2e.yaml). */
const SAMBA = { address: '\\\\samba\\envios', username: 'envios', password: 'secreto-e2e' }

/** Servidor SFTP del stack de pruebas (servicio «sftp» de deploy/tests/compose.e2e.yaml). */
const SFTP = { address: 'sftp://sftp/subidas', username: 'envios', password: 'secreto-e2e' }

test('envía el resultado de la ejecución planificada por correo, a una carpeta de red y por SFTP', async ({
  page,
  baseURL,
}) => {
  // El planificador lanza la consulta en el minuto siguiente: hay que esperar hasta 2 minutos.
  test.setTimeout(300_000)
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const credential = await api.post('/api/v1/db-credentials', {
    data: { name: unique('Samba'), username: SAMBA.username, password: SAMBA.password },
  })
  expect(credential.status(), await credential.text()).toBe(201)
  const credentialName = (await credential.json()).name as string

  // La administración define el destino en Conexiones → Destinos y lo prueba.
  const targetName = unique('Carpeta compartida')
  await page.goto('/admin/conexiones')
  await page.getByRole('tab', { name: 'Destinos' }).click()
  await page.getByRole('button', { name: 'Nuevo destino' }).click()
  const targetDialog = page.getByRole('dialog', { name: 'Nuevo destino' })
  await targetDialog.getByRole('textbox', { name: 'Nombre' }).fill(targetName)
  await targetDialog.getByRole('textbox', { name: /^Dirección/ }).fill(SAMBA.address)
  await targetDialog.getByRole('combobox', { name: /^Credencial/ }).click()
  await page.getByRole('option', { name: new RegExp(credentialName) }).click()
  await targetDialog.getByRole('button', { name: 'Probar destino' }).click()
  await expect(targetDialog.getByText(/^El destino funciona/)).toBeVisible({ timeout: 30_000 })
  await expect(targetDialog.getByText(/Se ha escrito y borrado un fichero de prueba/)).toBeVisible()
  await expectAccessible(page, 'formulario de destino')
  await targetDialog.getByRole('button', { name: 'Guardar' }).click()
  await expect(targetDialog).toBeHidden()
  await expect(page.getByText(targetName, { exact: true })).toBeVisible()

  // Un servidor SFTP: la primera prueba enseña la huella del servidor y hay que aceptarla.
  const sftpCredential = await api.post('/api/v1/db-credentials', {
    data: { name: unique('SFTP'), username: SFTP.username, password: SFTP.password },
  })
  expect(sftpCredential.status(), await sftpCredential.text()).toBe(201)
  const sftpCredentialName = (await sftpCredential.json()).name as string
  const sftpName = unique('Servidor SFTP')
  await page.getByRole('button', { name: 'Nuevo destino' }).click()
  await targetDialog.getByRole('textbox', { name: 'Nombre' }).fill(sftpName)
  await targetDialog.getByRole('combobox', { name: /^Tipo/ }).click()
  await page.getByRole('option', { name: 'SFTP' }).click()
  await targetDialog.getByRole('textbox', { name: /^Dirección/ }).fill(SFTP.address)
  await targetDialog.getByRole('combobox', { name: /^Credencial/ }).click()
  await page.getByRole('option', { name: new RegExp(sftpCredentialName) }).click()
  await targetDialog.getByRole('button', { name: 'Probar destino' }).click()
  const accept = targetDialog.getByRole('button', { name: /^Aceptar la huella SHA256:/ })
  await expect(accept).toBeVisible({ timeout: 30_000 })
  await accept.click()
  await expect(targetDialog.getByRole('textbox', { name: /^Huella del servidor/ })).toHaveValue(
    /^SHA256:/,
  )
  await targetDialog.getByRole('button', { name: 'Probar destino' }).click()
  await expect(targetDialog.getByText(/^El destino funciona/)).toBeVisible({ timeout: 30_000 })
  await expectAccessible(page, 'formulario de destino SFTP')
  await targetDialog.getByRole('button', { name: 'Guardar' }).click()
  await expect(targetDialog).toBeHidden()
  await expect(page.getByText(sftpName, { exact: true })).toBeVisible()

  const name = unique('Envío')
  const created = await api.post('/api/v1/queries', {
    data: { name, connection_id: connection.id, sql: 'SELECT name FROM app_role ORDER BY name' },
  })
  expect(created.status(), await created.text()).toBe(201)
  const query = await created.json()

  await page.goto(`/consultas/${query.id}`)
  await page.getByRole('tab', { name: 'Planificación' }).click()
  await expect(page.getByText('La consulta no tiene envíos.')).toBeVisible()
  await page.getByRole('button', { name: 'Nuevo envío' }).click()
  await page.getByRole('menuitem', { name: 'Por correo' }).click()

  const dialog = page.getByRole('dialog', { name: 'Nuevo envío por correo' })
  await dialog.getByRole('textbox', { name: 'Nombre del envío' }).fill('Roles a Ana')
  await dialog.getByRole('combobox', { name: 'Para' }).fill('ana@e2e.local')
  await dialog.getByRole('combobox', { name: 'Para' }).press('Enter')
  await dialog.getByRole('textbox', { name: 'Asunto' }).fill(`${name}: {filas} roles`)
  await dialog.getByRole('combobox', { name: 'Formato' }).click()
  await page.getByRole('option', { name: 'CSV' }).click()
  await dialog.getByRole('textbox', { name: /^Nombre del fichero/ }).fill('roles-{fecha:%Y%m%d}')
  await expectAccessible(page, 'formulario de envío')
  await dialog.getByRole('button', { name: 'Guardar el envío' }).click()
  await expect(dialog).toBeHidden()

  // Y otro a la carpeta de red, en una subcarpeta con la fecha.
  await page.getByRole('button', { name: 'Nuevo envío' }).click()
  await page.getByRole('menuitem', { name: 'A una carpeta de red' }).click()
  const smbDialog = page.getByRole('dialog', { name: 'Nuevo envío a una carpeta de red' })
  await smbDialog.getByRole('textbox', { name: 'Nombre del envío' }).fill('Roles al NAS')
  await smbDialog.getByRole('combobox', { name: /^Destino/ }).click()
  await page.getByRole('option', { name: new RegExp(targetName) }).click()
  await smbDialog.getByRole('textbox', { name: /^Subcarpeta/ }).fill('e2e/{fecha:%Y%m}')
  await expectAccessible(page, 'formulario de envío a carpeta')
  await smbDialog.getByRole('button', { name: 'Guardar el envío' }).click()
  await expect(smbDialog).toBeHidden()

  // Y al servidor SFTP, en la carpeta del destino.
  await page.getByRole('button', { name: 'Nuevo envío' }).click()
  await page.getByRole('menuitem', { name: 'A un servidor SFTP' }).click()
  const sftpDialog = page.getByRole('dialog', { name: 'Nuevo envío a un servidor SFTP' })
  await sftpDialog.getByRole('textbox', { name: 'Nombre del envío' }).fill('Roles por SFTP')
  await sftpDialog.getByRole('combobox', { name: /^Destino/ }).click()
  await page.getByRole('option', { name: new RegExp(sftpName) }).click()
  await sftpDialog.getByRole('button', { name: 'Guardar el envío' }).click()
  await expect(sftpDialog).toBeHidden()

  const envios = page.getByRole('table', { name: 'Envíos' })
  await expect(envios.getByText('ana@e2e.local')).toBeVisible()
  await expect(envios.getByText(targetName)).toBeVisible()
  await expect(envios.getByText(sftpName)).toBeVisible()
  await expect(page.getByText(/no tiene una planificación activa/)).toBeVisible()

  // Cada minuto: el planificador la lanza en cuanto lee la planificación.
  const plan = await api.put(`/api/v1/queries/${query.id}/schedule`, {
    data: { cron: '* * * * *' },
  })
  expect(plan.status(), await plan.text()).toBe(200)
  try {
    await page.reload()
    await page.getByRole('tab', { name: 'Planificación' }).click()
    const entregas = page.getByRole('table', { name: 'Entregas' })
    await expect(entregas.getByText('Entregado')).toHaveCount(3, { timeout: 180_000 })
    await expect(entregas.getByText('Adjunto').first()).toBeVisible()
    await expect(entregas.getByText(/^\\\\samba\\envios\\e2e\\\d{6}\\.+\.xlsx$/)).toBeVisible()
    await expect(entregas.getByText(/^sftp:\/\/sftp\/subidas\/.+\.xlsx$/)).toBeVisible()
    await expectAccessible(page, 'envíos e historial de entregas')
  } finally {
    await api.delete(`/api/v1/queries/${query.id}/schedule`)
  }

  // Reenviar repite una entrega con el mismo resultado, sin volver a ejecutar la consulta.
  const entregas = page.getByRole('table', { name: 'Entregas' })
  await entregas.getByRole('button', { name: 'Reenviar Roles al NAS' }).first().click()
  await expect(page.getByText(/^Entrega en cola/)).toBeVisible()
  const reenviada = entregas.getByRole('row').filter({ hasText: /Reenviada por / })
  await expect(reenviada).toContainText('Entregado', { timeout: 60_000 })
  await expect(reenviada).toContainText('Roles al NAS')

  const mailpit = await playwrightRequest.newContext({ baseURL: MAILPIT })
  const found = await mailpit.get('/api/v1/search', {
    params: { query: `subject:"${name}"` },
  })
  expect(found.ok(), await found.text()).toBe(true)
  const messages = ((await found.json()) as { messages: MailpitSummary[] }).messages
  expect(messages.length).toBeGreaterThan(0)
  const summary = messages[0]
  expect(summary.To.map((t) => t.Address)).toEqual(['ana@e2e.local'])
  expect(summary.Subject).toMatch(new RegExp(`^${name}: \\d+ roles$`))

  const message = await (await mailpit.get(`/api/v1/message/${summary.ID}`)).json()
  expect(message.Attachments).toHaveLength(1)
  expect(message.Attachments[0].FileName).toMatch(/^roles-\d{8}\.csv$/)
  expect(message.Text).toContain('Se adjunta el fichero')
  await mailpit.dispose()
  await api.dispose()
})
