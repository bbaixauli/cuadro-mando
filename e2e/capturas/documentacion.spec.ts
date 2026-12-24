import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS } from '../tests/support'

/**
 * Capturas de pantalla de la documentación (docs/img), con datos de ejemplo.
 *
 * Solo se ejecuta con CAPTURAS=1 y contra un stack limpio, para que no salgan los datos de las
 * demás pruebas: `make docs-capturas`. No comprueba funcionalidad (eso ya lo hacen las pruebas
 * E2E): solo espera a que cada pantalla esté lista.
 */

const DIR = process.env.CAPTURAS_DIR ?? '../docs/img'
const PROVINCIAS = ['Valencia', 'Alicante', 'Castellón', 'Murcia']
const CANALES = ['Tienda', 'Online']
const PROVINCIA_TARGETS = [
  'importe',
  'unidades',
  'canal',
  'evolucion',
  'provincias',
  'detalle',
].map((component_id) => ({ component_id, column: 'provincia' }))
const CANAL_TARGETS = PROVINCIA_TARGETS.map((t) => ({ ...t, column: 'canal' }))

test.describe.configure({ mode: 'serial' })
test.use({ viewport: { width: 1366, height: 820 } })

interface Datos {
  ventas: Creado
  cuadro: number
  consulta: number
  combinado: number
}
let datos: Datos

async function captura(page: Page, nombre: string, fullPage = false) {
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(600) // animaciones de los gráficos y transiciones
  await page.screenshot({ path: `${DIR}/${nombre}.png`, fullPage })
}

/** Objetos que devuelve la API: aquí solo se usan sus ids. */
interface Creado {
  id: number
  dataset_id: number
}

async function ok(respuesta: Awaited<ReturnType<APIRequestContext['post']>>): Promise<Creado> {
  expect(respuesta.ok(), await respuesta.text()).toBeTruthy()
  return (await respuesta.json()) as Creado
}

test.beforeAll(async ({ baseURL }) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)

  // Roles y usuarios.
  const direccion = await ok(
    await api.post('/api/v1/roles', {
      data: {
        name: 'Dirección',
        description: 'Ve todos los cuadros y la auditoría',
        permissions: ['audit.view'],
      },
    }),
  )
  const analistas = await ok(
    await api.post('/api/v1/roles', {
      data: {
        name: 'Analistas',
        description: 'Crean consultas y cuadros de mando',
        permissions: ['queries.create', 'dashboards.create', 'tables.manage'],
      },
    }),
  )
  const comercial = await ok(
    await api.post('/api/v1/roles', {
      data: {
        name: 'Comercial',
        description: 'Delegados de zona',
        ldap_groups: ['CN=Comercial,OU=Grupos,DC=empresa,DC=local'],
      },
    }),
  )
  for (const [username, display_name, role] of [
    ['ana.garcia', 'Ana García', analistas.id],
    ['luis.martin', 'Luis Martín', comercial.id],
    ['marta.lopez', 'Marta López', direccion.id],
  ] as const) {
    await ok(
      await api.post('/api/v1/users', {
        data: {
          username,
          display_name,
          email: `${username}@empresa.es`,
          password: 'Documentacion-Clave-2026',
          role_ids: [role],
        },
      }),
    )
  }
  await ok(
    await api.post('/api/v1/users/service-accounts', {
      data: {
        username: 'erp-integracion',
        display_name: 'Integración con el ERP',
        role_ids: [analistas.id],
      },
    }),
  )

  // Tabla interna con las ventas de un año.
  const ventas = await ok(
    await api.post('/api/v1/tables', {
      data: {
        name: 'Ventas mensuales',
        description: 'Ventas por mes, provincia y canal',
        columns: [
          { name: 'id', type: 'integer' },
          { name: 'mes', type: 'date', label: 'Mes' },
          { name: 'provincia', label: 'Provincia' },
          { name: 'canal', label: 'Canal' },
          { name: 'importe', type: 'number', label: 'Importe' },
          { name: 'unidades', type: 'integer', label: 'Unidades' },
        ],
        key_columns: ['id'],
      },
    }),
  )
  const rows = []
  for (let m = 1; m <= 12; m++) {
    for (const [p, provincia] of PROVINCIAS.entries()) {
      for (const [c, canal] of CANALES.entries()) {
        const base = (4 - p) * 9000 * (c === 0 ? 1 : 0.45)
        const estacional = 1 + 0.25 * Math.sin(((m - 3) / 12) * 2 * Math.PI) + m * 0.02
        const importe = Math.round(base * estacional + ((m * 37 + p * 11) % 900))
        rows.push({
          id: m * 100 + p * 10 + c,
          mes: `2026-${String(m).padStart(2, '0')}-01`,
          provincia,
          canal,
          importe,
          unidades: Math.round(importe / 42),
        })
      }
    }
  }
  await ok(await api.post(`/api/v1/tables/${ventas.id}/load`, { data: { rows } }))

  // Catálogo de provincias y un dataset combinado que lo cruza con las ventas.
  const provincias = await ok(
    await api.post('/api/v1/tables', {
      data: {
        name: 'Provincias',
        description: 'Comunidad autónoma de cada provincia',
        columns: [
          { name: 'nombre', label: 'Provincia' },
          { name: 'comunidad', label: 'Comunidad autónoma' },
        ],
        key_columns: ['nombre'],
      },
    }),
  )
  await ok(
    await api.post(`/api/v1/tables/${provincias.id}/load`, {
      data: {
        rows: PROVINCIAS.map((nombre) => ({
          nombre,
          comunidad: nombre === 'Murcia' ? 'Región de Murcia' : 'Comunitat Valenciana',
        })),
      },
    }),
  )
  const combinado = await ok(
    await api.post('/api/v1/datasets', {
      data: {
        name: 'Ventas por comunidad',
        description: 'Ventas mensuales con la comunidad autónoma de cada provincia',
        definition: {
          sources: [
            { alias: 'ventas', dataset_id: ventas.dataset_id },
            {
              alias: 'provincias',
              dataset_id: provincias.dataset_id,
              join: 'left',
              on: [{ source: 'ventas', column: 'provincia', other_column: 'nombre' }],
            },
          ],
          columns: [
            ...['mes', 'provincia', 'canal', 'importe'].map((column) => ({
              source: 'ventas',
              column,
              name: column,
            })),
            { source: 'provincias', column: 'comunidad', name: 'comunidad' },
          ],
        },
      },
    }),
  )

  // Tabla de mapeo para la seguridad de fila.
  const delegados = await ok(
    await api.post('/api/v1/tables', {
      data: {
        name: 'Delegados',
        description: 'Provincias de cada delegado comercial',
        columns: [
          { name: 'usuario', label: 'Usuario' },
          { name: 'provincia', label: 'Provincia' },
        ],
        key_columns: ['usuario', 'provincia'],
      },
    }),
  )
  await ok(
    await api.post(`/api/v1/tables/${delegados.id}/load`, {
      data: {
        rows: [
          { usuario: 'luis.martin', provincia: 'Valencia' },
          { usuario: 'luis.martin', provincia: 'Castellón' },
        ],
      },
    }),
  )
  await ok(
    await api.put(`/api/v1/datasets/${ventas.dataset_id}/security`, {
      data: {
        row_security: true,
        exempt_role_ids: [direccion.id, analistas.id],
        rules: [
          {
            role_id: comercial.id,
            column: 'provincia',
            source: 'table',
            table_id: delegados.id,
            table_match_column: 'usuario',
            table_value_column: 'provincia',
          },
        ],
        aggregation_rules: [],
      },
    }),
  )
  await ok(
    await api.put(`/api/v1/datasets/${ventas.dataset_id}/security/llm`, {
      data: { allowed: true, masked_columns: [] },
    }),
  )

  // Cuadro de mando publicado.
  const importe = { func: 'sum', column: 'importe', label: 'Importe', format: 'currency:EUR' }
  const d = ventas.dataset_id
  const cuadro = await ok(
    await api.post('/api/v1/dashboards', {
      data: {
        name: 'Ventas comerciales',
        description: 'Evolución de las ventas por provincia y canal',
        spec: {
          row_height: 50,
          components: [
            {
              id: 'importe',
              type: 'kpi',
              title: 'Importe del mes',
              position: { x: 0, y: 0, w: 3, h: 3 },
              data: { dataset_id: d, dimensions: ['mes'], measures: [importe] },
            },
            {
              id: 'unidades',
              type: 'kpi',
              title: 'Unidades del mes',
              position: { x: 3, y: 0, w: 3, h: 3 },
              data: {
                dataset_id: d,
                dimensions: ['mes'],
                measures: [
                  { func: 'sum', column: 'unidades', label: 'Unidades', format: 'number:0' },
                ],
              },
            },
            {
              id: 'canal',
              type: 'pie',
              title: 'Reparto por canal',
              position: { x: 6, y: 0, w: 6, h: 6 },
              options: { donut: true },
              data: { dataset_id: d, dimensions: ['canal'], measures: [importe] },
            },
            {
              id: 'evolucion',
              type: 'line',
              title: 'Evolución mensual por provincia',
              position: { x: 0, y: 3, w: 6, h: 6 },
              data: { dataset_id: d, dimensions: ['mes', 'provincia'], measures: [importe] },
            },
            {
              id: 'provincias',
              type: 'bar',
              title: 'Importe por provincia',
              position: { x: 6, y: 6, w: 6, h: 5 },
              data: {
                dataset_id: d,
                dimensions: ['provincia'],
                measures: [importe],
                sort: [{ column: 'm0', desc: true }],
              },
            },
            {
              id: 'detalle',
              type: 'pivot',
              title: 'Provincia por canal',
              position: { x: 0, y: 9, w: 6, h: 5 },
              data: { dataset_id: d, dimensions: ['provincia', 'canal'], measures: [importe] },
            },
          ],
          filters: [
            {
              id: 'provincia',
              label: 'Provincia',
              type: 'values',
              targets: PROVINCIA_TARGETS,
              source: { dataset_id: d, column: 'provincia' },
            },
            {
              id: 'canal',
              label: 'Canal',
              type: 'values',
              targets: CANAL_TARGETS,
              source: { dataset_id: d, column: 'canal' },
            },
          ],
        },
      },
    }),
  )
  await ok(await api.post(`/api/v1/dashboards/${cuadro.id}/publish`))
  for (const role of [direccion, comercial]) {
    await api.put(`/api/v1/sharing/dashboard/${cuadro.id}/roles/${role.id}`, {
      data: { permissions: ['view', 'download'] },
    })
  }

  // Conexión al PostgreSQL del stack y una consulta con parámetro, ya ejecutada.
  const servidor = await ok(
    await api.post('/api/v1/db-servers', {
      data: {
        name: 'PostgreSQL corporativo',
        engine: 'postgresql',
        host: 'postgres',
        database: 'cuadro_mando',
      },
    }),
  )
  const credencial = await ok(
    await api.post('/api/v1/db-credentials', {
      data: { name: 'Lector BI', username: 'cuadro_mando', password: 'cuadro_mando' },
    }),
  )
  const conexion = await ok(
    await api.post('/api/v1/connections', {
      data: {
        name: 'Almacén de datos',
        description: 'Réplica de solo lectura',
        server_id: servidor.id,
        credential_id: credencial.id,
        default_schema: 'public',
      },
    }),
  )
  // Primera versión sin pedidos ni orden; la segunda (abajo) los añade, para el historial.
  const consulta = await ok(
    await api.post('/api/v1/queries', {
      data: {
        name: 'Facturación mensual',
        description: 'Facturación por mes',
        connection_id: conexion.id,
        sql: [
          'SELECT',
          "  date_trunc('month', current_date) - (n - 1) * interval '1 month' AS mes,",
          '  round((52000 + 1800 * sin(n) + 950 * n)::numeric, 2) AS facturacion',
          'FROM generate_series(1, :meses) AS n',
        ].join('\n'),
        parameters: [{ name: 'meses', label: 'Meses', type: 'integer', default: 12 }],
        columns: [
          { name: 'mes', label: 'Mes', format: 'date' },
          { name: 'facturacion', label: 'Facturación', format: 'currency:EUR' },
          { name: 'pedidos', label: 'Pedidos', format: 'number:0' },
        ],
      },
    }),
  )
  await ok(
    await api.patch(`/api/v1/queries/${consulta.id}`, {
      data: {
        description: 'Facturación de los últimos meses',
        sql: [
          'SELECT',
          "  date_trunc('month', current_date) - (n - 1) * interval '1 month' AS mes,",
          '  round((52000 + 1800 * sin(n) + 950 * n)::numeric, 2) AS facturacion,',
          '  120 + (n * 7) % 30 AS pedidos',
          'FROM generate_series(1, :meses) AS n',
          'ORDER BY mes',
        ].join('\n'),
      },
    }),
  )
  await ok(
    await api.put(`/api/v1/queries/${consulta.id}/schedule`, {
      data: { cron: '0 6 * * 1-5', enabled: true, values: { meses: 12 } },
    }),
  )
  await ok(
    await api.post(`/api/v1/queries/${consulta.id}/run`, { data: { values: { meses: 12 } } }),
  )
  await expect
    .poll(
      async () => {
        const runs = await (await api.get(`/api/v1/queries/${consulta.id}/runs`)).json()
        return runs[0]?.status
      },
      { timeout: 60_000 },
    )
    .toBe('success')

  await ok(
    await api.post('/api/v1/tokens', {
      data: { name: 'Informe semanal en Excel', scopes: ['read'], expires_in_days: 180 },
    }),
  )
  // Favoritos: la estrella de la cabecera del cuadro sale marcada y el inicio los muestra.
  expect((await api.put(`/api/v1/favorites/dashboard/${cuadro.id}`)).status()).toBe(204)
  expect((await api.put(`/api/v1/favorites/table/${ventas.id}`)).status()).toBe(204)
  // Bienvenida y un destacado para todos en la página de inicio.
  await expect(
    await api.put('/api/v1/home-settings', {
      data: {
        welcome: {
          text: 'Bienvenidos al cuadro de mando de la organización. Los datos se actualizan cada noche.',
          links: [
            { label: 'Manual de usuario', url: 'https://intranet.example.org/manual' },
            { label: 'Soporte', url: 'mailto:soporte@example.org' },
          ],
        },
        featured: [{ object_type: 'dashboard', object_id: cuadro.id, role_ids: [] }],
      },
    }),
  ).toBeOK()
  await api.dispose()
  datos = { ventas, cuadro: cuadro.id, consulta: consulta.id, combinado: combinado.id }
})

test('acceso', async ({ browser }) => {
  const contexto = await browser.newContext({
    storageState: ANONYMOUS,
    viewport: { width: 1366, height: 820 },
  })
  const page = await contexto.newPage()
  await page.goto('/login')
  await expect(page.getByRole('button', { name: 'Entrar' })).toBeVisible()
  await captura(page, 'login')
  await contexto.close()
})

test('inicio y cuadros de mando', async ({ page }) => {
  // Abrir el cuadro lo deja en «Usados recientemente».
  await page.goto(`/cuadros/${datos.cuadro}`)
  await expect(page.getByRole('figure', { name: 'Gráfico: Importe por provincia' })).toBeVisible()
  await page.goto('/')
  await expect(page.getByRole('region', { name: 'Usados recientemente' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Sistema' })).toBeVisible()
  await captura(page, 'inicio', true)

  await page.goto(`/cuadros/${datos.cuadro}`)
  await expect(page.getByRole('figure', { name: 'Gráfico: Importe por provincia' })).toBeVisible()
  await captura(page, 'cuadro', true)

  await page.goto(`/cuadros/${datos.cuadro}/editar`)
  await expect(page.getByRole('heading', { name: 'Ventas comerciales' })).toBeVisible()
  await captura(page, 'editor-cuadro')
})

test('consultas', async ({ page }) => {
  await page.goto(`/consultas/${datos.consulta}`)
  await expect(page.getByRole('heading', { name: 'Facturación mensual' })).toBeVisible()
  await page.getByRole('button', { name: 'Vista previa' }).click()
  await expect(page.getByRole('table', { name: 'Vista previa' })).toBeVisible()
  await captura(page, 'consulta', true)

  await page.getByRole('tab', { name: 'Planificación' }).click()
  await expect(page.getByRole('table', { name: 'Historial de ejecuciones' })).toBeVisible()
  await captura(page, 'planificacion', true)

  await page.getByRole('tab', { name: 'Datos' }).click()
  await page.waitForLoadState('networkidle')
  await captura(page, 'datos')

  await page.getByRole('tab', { name: 'Historial' }).click()
  await expect(page.getByLabel('Línea añadida').first()).toBeVisible()
  await captura(page, 'historial', true)
})

test('envíos', async ({ page, baseURL }) => {
  // La entrega llega tras la ejecución planificada del minuto siguiente.
  test.setTimeout(240_000)
  const api = await adminApi(baseURL!, ADMIN_STATE)
  // Destino en la carpeta de red del stack de pruebas (servicio «samba»).
  const credencial = await ok(
    await api.post('/api/v1/db-credentials', {
      data: { name: 'Carpetas de Intervención', username: 'envios', password: 'secreto-e2e' },
    }),
  )
  const destino = await ok(
    await api.post('/api/v1/delivery-targets', {
      data: {
        name: 'NAS de Intervención',
        description: 'Carpeta compartida del servicio de Intervención',
        kind: 'smb',
        address: '\\\\samba\\envios',
        credential_id: credencial.id,
      },
    }),
  )
  await ok(
    await api.post(`/api/v1/queries/${datos.consulta}/deliveries`, {
      data: {
        name: 'Facturación al NAS',
        kind: 'smb',
        target_id: destino.id,
        export_format: 'csv',
        file_name: 'facturacion-{fecha:%Y%m%d}',
        options: { folder: 'facturacion/{fecha:%Y}', csv_delimiter: ';' },
      },
    }),
  )
  await ok(
    await api.post(`/api/v1/queries/${datos.consulta}/deliveries`, {
      data: {
        name: 'Facturación a Dirección',
        kind: 'email',
        export_format: 'xlsx',
        file_name: 'facturacion-{fecha:%Y%m%d}',
        options: {
          to: ['direccion@empresa.es'],
          bcc: ['archivo@empresa.es'],
          subject: 'Facturación mensual ({fecha:%d/%m/%Y})',
          failure_emails: ['sistemas@empresa.es'],
        },
      },
    }),
  )
  const plan = (cron: string) =>
    api.put(`/api/v1/queries/${datos.consulta}/schedule`, {
      data: { cron, enabled: true, values: { meses: 12 } },
    })
  await ok(await plan('* * * * *'))
  try {
    await expect
      .poll(
        async () => {
          const runs = await (
            await api.get(`/api/v1/queries/${datos.consulta}/deliveries/runs`)
          ).json()
          return runs.filter((r: { status: string }) => r.status === 'success').length
        },
        { timeout: 180_000 },
      )
      .toBeGreaterThanOrEqual(2)
  } finally {
    await ok(await plan('0 6 * * 1-5'))
  }
  await api.dispose()

  await page.goto(`/consultas/${datos.consulta}`)
  await page.getByRole('tab', { name: 'Planificación' }).click()
  await expect(page.getByRole('table', { name: 'Entregas' })).toBeVisible()
  await page.waitForLoadState('networkidle')
  await page
    .locator('.mantine-Card-root')
    .filter({ has: page.getByRole('heading', { name: 'Envíos', exact: true }) })
    .screenshot({ path: `${DIR}/envios.png` })

  await page.goto('/admin/conexiones')
  await page.getByRole('tab', { name: 'Destinos' }).click()
  await expect(page.getByText('NAS de Intervención', { exact: true })).toBeVisible()
  await captura(page, 'destinos')
})

test('tablas internas y seguridad', async ({ page }) => {
  await page.goto(`/tablas/${datos.ventas.id}`)
  await expect(page.getByRole('heading', { name: 'Ventas mensuales' })).toBeVisible()
  await captura(page, 'tabla')

  await page.getByRole('tab', { name: 'Seguridad' }).click()
  await expect(page.getByRole('switch', { name: 'Activar la seguridad de fila' })).toBeChecked()
  await captura(page, 'seguridad', true)

  await page.getByRole('tab', { name: 'Datos' }).click()
  await page.getByRole('button', { name: 'Analizar con LLM' }).click()
  const dialogo = page.getByRole('dialog', { name: /^Análisis con LLM/ })
  await dialogo.getByRole('button', { name: 'Analizar' }).click()
  await expect(dialogo.getByLabel('Análisis').getByRole('heading').first()).toBeVisible()
  await captura(page, 'analisis-llm')
})

test('datos combinados', async ({ page }) => {
  await page.goto(`/combinados/${datos.combinado}`)
  await expect(page.getByRole('table', { name: 'Datos' })).toContainText('Comunitat Valenciana')
  await page.getByRole('tab', { name: 'Definición' }).click()
  await page.getByRole('button', { name: 'Vista previa' }).click()
  await expect(page.getByRole('table', { name: 'Vista previa' })).toBeVisible()
  // Ventana alta en lugar de página completa: la cabecera fija se pintaría en medio.
  await page.setViewportSize({ width: 1366, height: 1500 })
  await page.evaluate(() => window.scrollTo(0, 0))
  await captura(page, 'combinado')
})

test('fuentes REST', async ({ page, baseURL }) => {
  // El servidor simulado del stack de pruebas hace de API de datos (e2e/fake-llm/server.py).
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const servidor = await ok(
    await api.post('/api/v1/db-servers', {
      data: {
        name: 'Portal de datos abiertos',
        engine: 'rest',
        base_url: 'http://fake-llm:4000/rest/',
        rest: { auth: 'bearer', check_path: 'ventas?page=1&size=1' },
      },
    }),
  )
  const credencial = await ok(
    await api.post('/api/v1/db-credentials', {
      data: { name: 'Token del portal', username: 'portal', password: 'e2e-token' },
    }),
  )
  const conexion = await ok(
    await api.post('/api/v1/connections', {
      data: { name: 'Datos abiertos', server_id: servidor.id, credential_id: credencial.id },
    }),
  )
  const peticion = {
    path: 'ventas',
    query: { anio: '{anio}' },
    records_path: 'data',
    pagination: { type: 'page', size_param: 'size', page_size: 50 },
  }
  const consulta = await ok(
    await api.post('/api/v1/queries', {
      data: {
        name: 'Ventas publicadas por año',
        connection_id: conexion.id,
        sql: JSON.stringify(peticion, null, 2),
        parameters: [{ name: 'anio', type: 'integer', required: true, default: 2026 }],
      },
    }),
  )
  await api.dispose()

  await page.goto(`/consultas/${consulta.id}`)
  await expect(page.getByRole('heading', { name: 'Ventas publicadas por año' })).toBeVisible()
  await page.getByRole('button', { name: 'Vista previa' }).click()
  await expect(page.getByRole('table', { name: 'Vista previa' })).toContainText('Castellón')
  await page.setViewportSize({ width: 1366, height: 1300 })
  await page.evaluate(() => window.scrollTo(0, 0))
  await captura(page, 'fuente-rest')
})

test('administración', async ({ page }) => {
  for (const [ruta, nombre, listo] of [
    ['/admin/usuarios', 'usuarios', 'Ana García'],
    ['/admin/roles', 'roles', 'Analistas'],
    ['/admin/conexiones', 'conexiones', 'Almacén de datos'],
    ['/admin/auditoria', 'auditoria', 'admin'],
    ['/tokens', 'tokens', 'Informe semanal en Excel'],
  ] as const) {
    await page.goto(ruta)
    await expect(page.getByText(listo).first()).toBeVisible()
    await captura(page, nombre)
  }

  await page.goto('/admin/conexiones')
  const fila = page.getByRole('row').filter({ hasText: 'Almacén de datos' })
  await fila.getByRole('button', { name: /^Acciones/ }).click()
  await page.getByRole('menuitem', { name: 'Probar conexión' }).click()
  await expect(page.getByText(/^Conexión correcta/)).toBeVisible({ timeout: 30_000 })
  await captura(page, 'probar-conexion')

  await page.goto('/admin/estado')
  await expect(page.getByText('BBDD interna').first()).toBeVisible()
  await expect(page.getByText(/Comprobando/)).toHaveCount(0, { timeout: 30_000 })
  await captura(page, 'estado', true)
})

test('apariencia', async ({ page }) => {
  await page.goto('/admin/apariencia')
  await expect(page.getByRole('heading', { level: 1, name: 'Apariencia' })).toBeVisible()
  await expect(page.getByLabel('Marca', { exact: true })).toBeVisible()
  await captura(page, 'apariencia', true)

  await page.getByRole('tab', { name: 'Página de inicio' }).click()
  await expect(page.getByRole('heading', { name: 'Destacados' })).toBeVisible()
  await captura(page, 'pagina-inicio', true)
})

test('configuración', async ({ page }) => {
  await page.goto('/admin/configuracion?grupo=llm')
  await expect(page.getByRole('heading', { level: 1, name: 'Configuración' })).toBeVisible()
  await page.getByRole('button', { name: 'Cargar modelos del servidor' }).click()
  await expect(page.getByText(/modelos del servidor/)).toBeVisible()
  await page.evaluate(() => window.scrollTo(0, 0))
  await captura(page, 'configuracion')
})
