import {
  Alert,
  Anchor,
  Button,
  Card,
  Grid,
  Group,
  Loader,
  Select,
  Stack,
  Tabs,
  Text,
  TextInput,
  Textarea,
  Title,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import {
  IconArrowLeft,
  IconCheck,
  IconDeviceFloppy,
  IconShare,
  IconSparkles,
} from '@tabler/icons-react'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { useCan } from '../../api/auth'
import type { ServerEngine } from '../../api/connections'
import {
  type ColumnMeta,
  type ParameterDef,
  type QueryDetail,
  useAvailableConnections,
  usePreview,
  useSaveQuery,
  useSavedQuery,
  useValidateSql,
} from '../../api/savedQueries'
import { errorMessage } from '../../app/errorMessage'
import { SchemaExplorer } from '../../components/SchemaExplorer'
import { ShareModal } from '../../components/ShareModal'
import { SqlEditor, type SqlEditorHandle } from '../../components/SqlEditor'
import { ColumnsEditor, ParametersEditor, PreviewPanel } from './QueryParts'
import { canRunQuery, mergeColumns, toJson, type Values } from './queryValues'
import { DataPanel } from './DataPanel'
import { RunQueryButton } from './RunQuery'
import { SchedulePanel } from './SchedulePanel'
import { SecurityPanel } from './SecurityPanel'
import { SqlAssistant } from './SqlAssistant'
import { VersionsPanel } from './VersionsPanel'
import { useLlmStatus } from '../../api/llm'
import { REST_TEMPLATE, RestHelp } from './RestHelp'
import { PageTitle } from '../../components/PageTitle'
import { FavoriteButton } from '../../components/Favorites'

/** Crear (``/consultas/nueva``) o editar (``/consultas/:id``) una consulta. */
export function QueryEditorPage() {
  const { t } = useTranslation()
  const { id } = useParams()
  const queryId = id === undefined ? null : Number(id)
  const query = useSavedQuery(queryId)

  if (queryId !== null && query.isPending) return <Loader aria-label={t('explorer.loading')} />
  if (query.error) return <Alert color="red">{errorMessage(query.error, t)}</Alert>
  // La clave reinicia el formulario al pasar de «nueva» a la consulta recién creada.
  return <QueryForm key={query.data?.id ?? 'new'} initial={query.data} />
}

function QueryForm({ initial }: { initial: QueryDetail | undefined }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const can = useCan()
  // Quien solo edita una consulta compartida no elige conexión (ni puede listarlas).
  const connections = useAvailableConnections(can('queries.create'))
  const save = useSaveQuery()
  const validate = useValidateSql()
  const preview = usePreview()
  const editor = useRef<SqlEditorHandle>(null)

  const [name, setName] = useState(initial?.name ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const [connectionId, setConnectionId] = useState<number | null>(initial?.connection.id ?? null)
  const [sql, setSql] = useState(initial?.sql ?? '')
  const [parameters, setParameters] = useState<ParameterDef[]>(initial?.parameters ?? [])
  const [columns, setColumns] = useState<ColumnMeta[]>(initial?.columns ?? [])
  const [values, setValues] = useState<Values>({})
  const [limit, setLimit] = useState(100)
  const [sharing, setSharing] = useState(false)
  const [assisting, setAssisting] = useState(false)
  const [searchParams] = useSearchParams()
  const [tab, setTab] = useState<string | null>(
    initial && searchParams.get('pestana') === 'planificacion' ? 'schedule' : 'sql',
  )
  const llm = useLlmStatus()

  const canEdit = initial ? initial.permissions.includes('edit') : can('queries.create')
  const readOnly = !canEdit
  const engine: ServerEngine | undefined =
    connections.data?.find((c) => c.id === connectionId)?.engine ?? initial?.connection.engine
  const rest = engine === 'rest'
  // El asistente lee el esquema de la conexión: quien crea consultas o gestiona conexiones.
  const canAssist =
    canEdit &&
    connectionId !== null &&
    engine !== 'rest' &&
    (can('queries.create') || can('connections.manage')) &&
    llm.data?.use_cases.sql === true
  const connectionOptions = (connections.data ?? []).map((c) => ({
    value: String(c.id),
    label: c.name,
  }))
  // La conexión de una consulta guardada puede estar desactivada: se muestra igualmente.
  if (initial && !connectionOptions.some((o) => o.value === String(initial.connection.id))) {
    connectionOptions.push({ value: String(initial.connection.id), label: initial.connection.name })
  }

  const runValidate = (params: ParameterDef[] = parameters) => {
    if (connectionId === null) return
    validate.mutate({ connection_id: connectionId, sql, parameters: params })
  }

  const declareMissing = () => {
    const missing = validate.data?.undeclared ?? []
    const next = [
      ...parameters,
      ...missing.map((n): ParameterDef => ({ name: n, type: 'string', required: true })),
    ]
    setParameters(next)
    runValidate(next)
  }

  const runPreview = () => {
    if (connectionId === null) return
    const json = Object.fromEntries(
      parameters
        .filter((p) => values[p.name] !== undefined)
        .map((p) => [p.name, toJson(p.type, values[p.name]!)]),
    )
    preview.mutate(
      {
        connection_id: connectionId,
        sql,
        parameters,
        values: json,
        limit,
        query_id: initial?.id ?? null,
      },
      { onSuccess: (result) => setColumns((current) => mergeColumns(current, result)) },
    )
  }

  const submit = () => {
    if (connectionId === null) return
    const body = {
      name,
      description: description || null,
      connection_id: connectionId,
      sql,
      parameters,
      columns,
    }
    save.mutate(
      { id: initial?.id, body },
      {
        onSuccess: (saved) => {
          notifications.show({ color: 'green', message: t('queries.saved') })
          if (!initial) navigate(`/consultas/${saved.id}`, { replace: true })
        },
      },
    )
  }

  /** Tras restaurar una versión, el formulario pasa a su definición. */
  const loadDefinition = (detail: QueryDetail) => {
    setName(detail.name)
    setDescription(detail.description ?? '')
    setConnectionId(detail.connection.id)
    setSql(detail.sql)
    setParameters(detail.parameters)
    setColumns(detail.columns)
    validate.reset()
  }

  const dirty =
    initial !== undefined &&
    (name !== initial.name ||
      description !== (initial.description ?? '') ||
      connectionId !== initial.connection.id ||
      sql !== initial.sql ||
      JSON.stringify(parameters) !== JSON.stringify(initial.parameters) ||
      JSON.stringify(columns) !== JSON.stringify(initial.columns))

  // «Ejecutar» lanza la versión guardada: se avisa si el SQL o los parámetros han cambiado.
  const unsaved =
    initial !== undefined &&
    (sql !== initial.sql || JSON.stringify(parameters) !== JSON.stringify(initial.parameters))

  const validation = validate.data
  return (
    <Stack>
      <Group justify="space-between">
        <Group gap="xs">
          <Anchor component={Link} to="/consultas" aria-label={t('queries.back')}>
            <IconArrowLeft size={18} />
          </Anchor>
          <PageTitle>{initial?.name ?? t('queries.new')}</PageTitle>
          {initial && <FavoriteButton type="query" id={initial.id} name={initial.name} />}
        </Group>
        <Group>
          {initial && canRunQuery(initial) && (
            <RunQueryButton
              query={initial}
              variant="light"
              unsaved={unsaved}
              onQueued={() => setTab('schedule')}
            />
          )}
          {initial?.permissions.includes('edit') && (
            <Button
              variant="default"
              leftSection={<IconShare size={16} />}
              onClick={() => setSharing(true)}
            >
              {t('queries.share')}
            </Button>
          )}
          {canEdit && (
            <Button
              leftSection={<IconDeviceFloppy size={16} />}
              onClick={submit}
              loading={save.isPending}
              disabled={!name.trim() || !sql.trim() || connectionId === null}
            >
              {t('common.save')}
            </Button>
          )}
        </Group>
      </Group>
      {readOnly && <Alert color="blue">{t('queries.readOnly')}</Alert>}
      {save.error && <Alert color="red">{errorMessage(save.error, t)}</Alert>}

      <Grid>
        <Grid.Col span={{ base: 12, md: 6 }}>
          <TextInput
            label={t('queries.name')}
            value={name}
            onChange={(e) => setName(e.currentTarget.value)}
            readOnly={readOnly}
            required
            maxLength={200}
          />
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 6 }}>
          <Select
            label={t('queries.connection')}
            data={connectionOptions}
            value={connectionId === null ? null : String(connectionId)}
            onChange={(v) => {
              const next = v === null ? null : Number(v)
              setConnectionId(next)
              // Una consulta nueva sobre una fuente REST parte de una petición de ejemplo.
              const chosen = connections.data?.find((c) => c.id === next)
              if (chosen?.engine === 'rest' && !sql.trim()) setSql(REST_TEMPLATE)
            }}
            readOnly={readOnly || (initial !== undefined && !can('queries.create'))}
            required
            searchable
            allowDeselect={false}
          />
        </Grid.Col>
        <Grid.Col span={12}>
          <Textarea
            label={t('queries.description')}
            value={description}
            onChange={(e) => setDescription(e.currentTarget.value)}
            readOnly={readOnly}
            autosize
            minRows={1}
            maxLength={1000}
          />
        </Grid.Col>
      </Grid>

      <Tabs value={tab} onChange={setTab} keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="sql">
            {rest ? t('queries.tabs.request') : t('queries.tabs.sql')}
          </Tabs.Tab>
          <Tabs.Tab value="parameters">
            {t('queries.tabs.parameters')} ({parameters.length})
          </Tabs.Tab>
          <Tabs.Tab value="columns">
            {t('queries.tabs.columns')} ({columns.length})
          </Tabs.Tab>
          {initial && <Tabs.Tab value="schedule">{t('queries.tabs.schedule')}</Tabs.Tab>}
          {initial && <Tabs.Tab value="data">{t('queries.tabs.data')}</Tabs.Tab>}
          {initial && canEdit && <Tabs.Tab value="security">{t('queries.tabs.security')}</Tabs.Tab>}
          {initial && <Tabs.Tab value="history">{t('queries.tabs.history')}</Tabs.Tab>}
        </Tabs.List>

        <Tabs.Panel value="sql" pt="sm">
          <Grid>
            <Grid.Col span={{ base: 12, lg: 8 }}>
              <Stack gap="xs">
                <SqlEditor
                  ref={editor}
                  label={rest ? t('queries.rest.request') : t('queries.sql')}
                  value={sql}
                  onChange={setSql}
                  engine={engine}
                  readOnly={readOnly}
                />
                <Group justify="space-between" align="start">
                  <Text size="xs" c="dimmed">
                    {rest ? t('queries.rest.help') : t('queries.sqlHelp')}
                  </Text>
                  <Group gap="xs">
                    {canAssist && (
                      <Button
                        size="xs"
                        variant="light"
                        leftSection={<IconSparkles size={14} />}
                        onClick={() => setAssisting(true)}
                      >
                        {t('queries.assistant.open')}
                      </Button>
                    )}
                    <Button
                      size="xs"
                      variant="light"
                      leftSection={<IconCheck size={14} />}
                      onClick={() => runValidate()}
                      loading={validate.isPending}
                      disabled={connectionId === null || !sql.trim()}
                    >
                      {t('queries.validate')}
                    </Button>
                  </Group>
                </Group>
                {validate.error && <Alert color="red">{errorMessage(validate.error, t)}</Alert>}
                {validation && (
                  <Alert
                    color={validation.valid && !validation.undeclared.length ? 'green' : 'red'}
                    p="xs"
                  >
                    <Stack gap={4}>
                      {validation.valid &&
                        !validation.undeclared.length &&
                        t(rest ? 'queries.rest.valid' : 'queries.valid')}
                      {validation.errors.map((e, i) => (
                        <Text key={i} size="sm">
                          {e.line ? `[${e.line}:${e.column}] ` : ''}
                          {e.message}
                        </Text>
                      ))}
                      {validation.undeclared.length > 0 && (
                        <Group gap="xs">
                          <Text size="sm">
                            {t('queries.undeclared', { names: validation.undeclared.join(', ') })}
                          </Text>
                          {!readOnly && (
                            <Button size="compact-xs" variant="white" onClick={declareMissing}>
                              {t('queries.detectParameters')}
                            </Button>
                          )}
                        </Group>
                      )}
                      {validation.unused.length > 0 && (
                        <Text size="sm" c="dimmed">
                          {t('queries.unused', { names: validation.unused.join(', ') })}
                        </Text>
                      )}
                    </Stack>
                  </Alert>
                )}
              </Stack>
            </Grid.Col>
            <Grid.Col span={{ base: 12, lg: 4 }}>
              {rest ? (
                <RestHelp
                  readOnly={readOnly}
                  onTemplate={() => {
                    setSql(REST_TEMPLATE)
                    validate.reset()
                  }}
                />
              ) : (
                <Card withBorder padding="xs">
                  <Text size="sm" fw={500} mb="xs">
                    {t('queries.explorer')}
                  </Text>
                  {connectionId === null ? (
                    <Text size="sm" c="dimmed">
                      {t('queries.chooseConnection')}
                    </Text>
                  ) : (
                    <SchemaExplorer
                      connectionId={connectionId}
                      height={320}
                      onPick={readOnly ? undefined : (text) => editor.current?.insert(text)}
                    />
                  )}
                </Card>
              )}
            </Grid.Col>
          </Grid>
        </Tabs.Panel>
        <Tabs.Panel value="parameters" pt="sm">
          <ParametersEditor parameters={parameters} onChange={setParameters} readOnly={readOnly} />
        </Tabs.Panel>
        <Tabs.Panel value="columns" pt="sm">
          <ColumnsEditor columns={columns} onChange={setColumns} readOnly={readOnly} />
        </Tabs.Panel>
        {initial && (
          <Tabs.Panel value="schedule" pt="sm">
            <SchedulePanel query={initial} />
          </Tabs.Panel>
        )}
        {initial && (
          <Tabs.Panel value="data" pt="sm">
            <DataPanel query={initial} />
          </Tabs.Panel>
        )}
        {initial && canEdit && (
          <Tabs.Panel value="security" pt="sm">
            <SecurityPanel query={initial} />
          </Tabs.Panel>
        )}
        {initial && (
          <Tabs.Panel value="history" pt="sm">
            <VersionsPanel
              query={initial}
              canEdit={canEdit}
              dirty={dirty}
              onRestored={loadDefinition}
            />
          </Tabs.Panel>
        )}
      </Tabs>

      {canEdit && (
        <Card withBorder>
          <Title order={2} size="h3" mb="sm">
            {t('queries.preview.title')}
          </Title>
          <PreviewPanel
            parameters={parameters}
            values={values}
            onValues={setValues}
            limit={limit}
            onLimit={setLimit}
            onRun={runPreview}
            running={preview.isPending}
            result={preview.data}
            error={preview.error ? errorMessage(preview.error, t) : null}
            canRun={connectionId !== null && sql.trim() !== ''}
          />
        </Card>
      )}

      {canAssist && assisting && (
        <SqlAssistant
          connectionId={connectionId}
          currentSql={sql}
          parameters={parameters.map((p) => p.name)}
          opened
          onClose={() => setAssisting(false)}
          onAccept={(proposed) => {
            setSql(proposed)
            validate.reset()
            notifications.show({ color: 'blue', message: t('queries.assistant.accepted') })
          }}
        />
      )}

      {initial && (
        <ShareModal
          objectType="query"
          objectId={initial.id}
          name={initial.name}
          opened={sharing}
          onClose={() => setSharing(false)}
        />
      )}
    </Stack>
  )
}
