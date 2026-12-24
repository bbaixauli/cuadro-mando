import 'react-grid-layout/css/styles.css'
import 'react-resizable/css/styles.css'
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Drawer,
  Group,
  Loader,
  Menu,
  Modal,
  NumberInput,
  Paper,
  ScrollArea,
  Stack,
  Text,
  Textarea,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { useHotkeys } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import {
  IconArrowBackUp,
  IconArrowForwardUp,
  IconCopy,
  IconDeviceFloppy,
  IconEye,
  IconFilter,
  IconGripVertical,
  IconPlus,
  IconSettings,
  IconTrash,
  IconX,
} from '@tabler/icons-react'
import { useCallback, useMemo, useRef, useState } from 'react'
import ReactGridLayout, { type Layout, useContainerWidth } from 'react-grid-layout'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useBeforeUnload, useBlocker, useParams } from 'react-router'
import {
  type DashboardComponent,
  type DashboardDetail,
  type DashboardSpec,
  useDashboard,
  usePreviewComponent,
  usePublishDashboard,
  useSaveDashboard,
} from '../../../api/dashboards'
import { useDatasets } from '../../../api/datasets'
import { ApiError } from '../../../api/errors'
import { errorMessage } from '../../../app/errorMessage'
import { ChartWidget } from '../../../charts/ChartWidget'
import { SeriesColorsProvider } from '../../../charts/colors'
import { NotFoundPage } from '../../NotFoundPage'
import { FilterBar } from '../filters/FilterBar'
import { differsFromInitial, type FilterValues, initialValues, valuesFor } from '../filters/values'
import { ComponentConfig } from './ComponentConfig'
import { FiltersConfig } from './FiltersConfig'
import { type History, initHistory, push, redo, seal, undo } from './history'
import {
  addComponent,
  applyLayout,
  blockingFilterIssues,
  COMPONENT_TYPES,
  componentIssues,
  duplicateComponent,
  GRID_COLUMNS,
  MAX_COMPONENTS,
  removeComponent,
  specIssues,
  updateComponent,
} from './model'
import { PageTitle } from '../../../components/PageTitle'

/** Lo que se edita y se guarda. */
interface Draft {
  name: string
  description: string | null
  spec: DashboardSpec
}

const GAP = 12

export function DashboardEditorPage() {
  const { t } = useTranslation()
  const id = Number(useParams().id)
  const dashboard = useDashboard(id, true)
  // Se incrementa al recargar la versión guardada (conflicto): reinicia el editor.
  const [generation, setGeneration] = useState(0)
  if (dashboard.isPending) return <Loader size="sm" aria-label={t('explorer.loading')} />
  if (dashboard.error) {
    if ('status' in dashboard.error && dashboard.error.status === 404) return <NotFoundPage />
    return <Alert color="red">{errorMessage(dashboard.error, t)}</Alert>
  }
  if (!dashboard.data.permissions.includes('edit'))
    return <Navigate to={`/cuadros/${id}`} replace />
  return (
    <Editor
      key={generation}
      dashboard={dashboard.data}
      onReload={() => void dashboard.refetch().then(() => setGeneration((g) => g + 1))}
    />
  )
}

function toDraft(d: DashboardDetail): Draft {
  return { name: d.name, description: d.description ?? null, spec: d.spec }
}

function Editor({ dashboard, onReload }: { dashboard: DashboardDetail; onReload: () => void }) {
  const { t } = useTranslation()
  const save = useSaveDashboard()
  const publish = usePublishDashboard()
  const datasets = useDatasets()
  const [history, setHistory] = useState<History<Draft>>(() => initHistory(toDraft(dashboard)))
  const [saved, setSaved] = useState<Draft>(history.present)
  const revision = useRef(dashboard.revision)
  const [selected, setSelected] = useState<string | null>(null)
  const [settings, setSettings] = useState(false)
  const [filtersOpen, setFiltersOpen] = useState(false)
  // Valores que se prueban en la barra de filtros; los que no se tocan siguen al valor inicial.
  const [overrides, setOverrides] = useState<FilterValues>({})
  const [conflict, setConflict] = useState(false)
  const { width, containerRef, mounted } = useContainerWidth({ measureBeforeMount: true })

  const draft = history.present
  const { spec } = draft
  const dirty = draft !== saved
  const issues = useMemo(() => specIssues(spec), [spec])
  const filterIssues = useMemo(() => blockingFilterIssues(spec), [spec])
  const filterIssueCount = filterIssues.size
  // En la barra de prueba, solo los filtros completos.
  const readyFilters = useMemo(
    () => spec.filters.filter((f) => !filterIssues.has(f.id)),
    [spec.filters, filterIssues],
  )
  const values = useMemo(() => {
    const initial = initialValues(spec.filters)
    for (const id of Object.keys(initial)) if (id in overrides) initial[id] = overrides[id] ?? null
    return initial
  }, [spec.filters, overrides])
  const selectedComponent = spec.components.find((c) => c.id === selected) ?? null

  const change = useCallback((update: (d: Draft) => Draft, group?: string) => {
    setHistory((h) => push(h, update(h.present), group ?? null))
  }, [])
  const changeSpec = useCallback(
    (update: (s: DashboardSpec) => DashboardSpec, group?: string) =>
      change((d) => {
        const next = update(d.spec)
        return next === d.spec ? d : { ...d, spec: next }
      }, group),
    [change],
  )

  /** Guarda el borrador con la revisión indicada; si `force`, reintenta con la actual. */
  function submit(rev: number, force: boolean) {
    const current = draft
    save.mutate(
      { id: dashboard.id, body: { ...current, revision: rev } },
      {
        onSuccess: (result) => {
          setSaved(current)
          revision.current = result.revision
          setHistory((h) => seal(h))
          notifications.show({ color: 'green', message: t('dashboards.editor.saved') })
        },
        onError: (error) => {
          if (!(error instanceof ApiError) || error.code !== 'revision_conflict') return
          const latest = (error.detail as { revision?: number } | undefined)?.revision
          if (force && latest) {
            revision.current = latest
            submit(latest, false)
          } else setConflict(true)
        },
      },
    )
  }

  const doSave = (force = false) => {
    if (issues.size || filterIssueCount) {
      notifications.show({ color: 'yellow', message: t('dashboards.editor.fixIssues') })
      if (filterIssueCount) setFiltersOpen(true)
      return
    }
    submit(revision.current, force)
  }

  const remove = useCallback(
    (componentId: string) => {
      changeSpec((s) => removeComponent(s, componentId))
      setSelected((current) => (current === componentId ? null : current))
    },
    [changeSpec],
  )

  useHotkeys([
    ['mod+Z', () => setHistory(undo)],
    ['mod+shift+Z', () => setHistory(redo)],
    ['mod+Y', () => setHistory(redo)],
    ['mod+S', () => doSave()],
    ['Delete', () => selected && remove(selected)],
    ['Escape', () => setSelected(null)],
  ])

  // Avisos al salir con cambios sin guardar.
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    dirty ? currentLocation.pathname !== nextLocation.pathname : false,
  )
  useBeforeUnload(
    useCallback(
      (event: BeforeUnloadEvent) => {
        if (dirty) event.preventDefault()
      },
      [dirty],
    ),
  )

  const add = (type: DashboardComponent['type']) => {
    // El dataset del componente seleccionado (o del último) suele ser el que se quiere.
    const reference = selectedComponent ?? spec.components.at(-1)
    const result = addComponent(spec, type, reference?.data?.dataset_id ?? 0)
    changeSpec(() => result.spec)
    setSelected(result.id)
  }

  const layout: Layout = spec.components.map((c) => ({
    i: c.id,
    x: c.position.x,
    y: c.position.y,
    w: c.position.w,
    h: c.position.h,
    minW: 2,
    minH: 2,
  }))

  return (
    <Stack gap="sm">
      <Group justify="space-between" align="center">
        <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
          <PageTitle lineClamp={1}>{draft.name}</PageTitle>
          <Tooltip label={t('dashboards.editor.settings')}>
            <ActionIcon
              variant="subtle"
              aria-label={t('dashboards.editor.settings')}
              onClick={() => setSettings(true)}
            >
              <IconSettings size={18} />
            </ActionIcon>
          </Tooltip>
          {dirty ? (
            <Badge color="yellow" variant="light">
              {t('dashboards.editor.unsaved')}
            </Badge>
          ) : (
            dashboard.published_at === null && (
              <Badge variant="light">{t('dashboards.draft')}</Badge>
            )
          )}
        </Group>
        <Group gap="xs" wrap="nowrap">
          <Menu position="bottom-end">
            <Menu.Target>
              <Button
                leftSection={<IconPlus size={16} />}
                variant="light"
                disabled={spec.components.length >= MAX_COMPONENTS}
              >
                {t('dashboards.editor.add')}
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              {COMPONENT_TYPES.map((type) => (
                <Menu.Item key={type} onClick={() => add(type)}>
                  {t(`dashboards.types.${type}`)}
                </Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
          <Button
            variant="default"
            leftSection={<IconFilter size={16} />}
            color={filterIssueCount ? 'yellow' : undefined}
            onClick={() => setFiltersOpen(true)}
          >
            {t('dashboards.filters.button', { count: spec.filters.length })}
          </Button>
          <Tooltip label={t('dashboards.editor.undo')}>
            <ActionIcon
              variant="default"
              size="lg"
              aria-label={t('dashboards.editor.undo')}
              disabled={!history.past.length}
              onClick={() => setHistory(undo)}
            >
              <IconArrowBackUp size={18} />
            </ActionIcon>
          </Tooltip>
          <Tooltip label={t('dashboards.editor.redo')}>
            <ActionIcon
              variant="default"
              size="lg"
              aria-label={t('dashboards.editor.redo')}
              disabled={!history.future.length}
              onClick={() => setHistory(redo)}
            >
              <IconArrowForwardUp size={18} />
            </ActionIcon>
          </Tooltip>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            loading={save.isPending}
            disabled={!dirty}
            onClick={() => doSave()}
          >
            {t('dashboards.editor.save')}
          </Button>
          <Tooltip label={t('dashboards.editor.saveFirst')} disabled={!dirty}>
            <Button
              variant="default"
              disabled={dirty}
              loading={publish.isPending}
              onClick={() =>
                publish.mutate(
                  { id: dashboard.id, publish: true },
                  {
                    onSuccess: () =>
                      notifications.show({ color: 'green', message: t('dashboards.publishedOk') }),
                  },
                )
              }
            >
              {t('dashboards.publish')}
            </Button>
          </Tooltip>
          <Button
            variant="subtle"
            leftSection={<IconEye size={16} />}
            component={Link}
            to={`/cuadros/${dashboard.id}`}
          >
            {t('dashboards.editor.view')}
          </Button>
        </Group>
      </Group>
      {save.error &&
        !conflict &&
        !(save.error instanceof ApiError && save.error.code === 'revision_conflict') && (
          <Alert color="red" withCloseButton onClose={() => save.reset()}>
            {errorMessage(save.error, t)}
          </Alert>
        )}

      <FilterBar
        filters={readyFilters}
        values={values}
        onChange={(id, value) => setOverrides((o) => ({ ...o, [id]: value }))}
        origin={(f) => (f.source ? { source: f.source } : null)}
        onReset={differsFromInitial(readyFilters, values) ? () => setOverrides({}) : undefined}
      />

      <Group align="flex-start" gap="sm" wrap="nowrap">
        <Box ref={containerRef} style={{ flex: 1, minWidth: 0 }}>
          {spec.components.length === 0 && (
            <Paper withBorder p="xl" ta="center" c="dimmed">
              {t('dashboards.editor.emptyHelp')}
            </Paper>
          )}
          <SeriesColorsProvider>
            {mounted && (
              <ReactGridLayout
                layout={layout}
                width={width}
                gridConfig={{
                  cols: GRID_COLUMNS,
                  rowHeight: spec.row_height,
                  margin: [GAP, GAP],
                  containerPadding: [0, 0],
                }}
                dragConfig={{ handle: '.cm-drag-handle' }}
                onLayoutChange={(next) => changeSpec((s) => applyLayout(s, next), 'layout')}
                onDragStop={() => setHistory(seal)}
                onResizeStop={() => setHistory(seal)}
              >
                {spec.components.map((component) => (
                  <div
                    key={component.id}
                    onPointerDown={() => setSelected(component.id)}
                    style={{
                      borderRadius: 'var(--mantine-radius-md)',
                      outline:
                        component.id === selected
                          ? '2px solid var(--mantine-primary-color-filled)'
                          : issues.has(component.id)
                            ? '2px dashed var(--mantine-color-yellow-6)'
                            : undefined,
                      outlineOffset: 2,
                    }}
                  >
                    <EditorItem
                      component={component}
                      spec={spec}
                      values={values}
                      onDuplicate={() => {
                        const result = duplicateComponent(spec, component.id)
                        if (result) {
                          changeSpec(() => result.spec)
                          setSelected(result.id)
                        }
                      }}
                      onRemove={() => remove(component.id)}
                    />
                  </div>
                ))}
              </ReactGridLayout>
            )}
          </SeriesColorsProvider>
        </Box>

        {selectedComponent && (
          <Paper
            withBorder
            p="sm"
            w={340}
            component="aside"
            aria-label={t('dashboards.editor.configOf', {
              name: selectedComponent.title || selectedComponent.id,
            })}
            style={{
              position: 'sticky',
              top: 'var(--app-shell-header-height, 0px)',
              flexShrink: 0,
            }}
          >
            <Group justify="space-between" mb="xs">
              <Text fw={600}>{t('dashboards.editor.component')}</Text>
              <ActionIcon
                variant="subtle"
                aria-label={t('dashboards.editor.closePanel')}
                onClick={() => setSelected(null)}
              >
                <IconX size={16} />
              </ActionIcon>
            </Group>
            <ScrollArea.Autosize mah="calc(100vh - 200px)" offsetScrollbars>
              <ComponentConfig
                component={selectedComponent}
                datasets={datasets.data ?? []}
                onChange={(update, group) =>
                  changeSpec((s) => updateComponent(s, selectedComponent.id, update), group)
                }
              />
            </ScrollArea.Autosize>
          </Paper>
        )}
      </Group>

      <Drawer
        opened={filtersOpen}
        onClose={() => setFiltersOpen(false)}
        position="right"
        size={440}
        title={t('dashboards.filters.title')}
      >
        <FiltersConfig spec={spec} datasets={datasets.data ?? []} onChange={changeSpec} />
      </Drawer>
      <SettingsModal
        opened={settings}
        draft={draft}
        onClose={() => setSettings(false)}
        onChange={(patch) => change((d) => ({ ...d, ...patch }))}
      />
      <Modal
        opened={conflict}
        onClose={() => setConflict(false)}
        title={t('dashboards.editor.conflictTitle')}
      >
        <Stack>
          <Text>{t('dashboards.editor.conflictText')}</Text>
          <Group justify="flex-end">
            <Button
              variant="default"
              onClick={() => {
                // Se pierde lo propio: se recarga la versión guardada (el editor se reinicia).
                setConflict(false)
                save.reset()
                onReload()
              }}
            >
              {t('dashboards.editor.reload')}
            </Button>
            <Button
              color="red"
              onClick={() => {
                setConflict(false)
                doSave(true)
              }}
            >
              {t('dashboards.editor.overwrite')}
            </Button>
          </Group>
        </Stack>
      </Modal>
      <Modal
        opened={blocker.state === 'blocked'}
        onClose={() => blocker.reset?.()}
        title={t('dashboards.editor.leaveTitle')}
      >
        <Stack>
          <Text>{t('dashboards.editor.leaveText')}</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => blocker.reset?.()}>
              {t('dashboards.editor.stay')}
            </Button>
            <Button color="red" onClick={() => blocker.proceed?.()}>
              {t('dashboards.editor.leave')}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  )
}

/** Componente en la rejilla con su vista previa en vivo y sus acciones. */
function EditorItem({
  component,
  spec,
  values,
  onDuplicate,
  onRemove,
}: {
  component: DashboardComponent
  spec: DashboardSpec
  values: FilterValues
  onDuplicate: () => void
  onRemove: () => void
}) {
  const { t } = useTranslation()
  const ready = component.type !== 'text' && componentIssues(component).length === 0
  // Solo los filtros completos que le afectan: cambiar otros no repite su consulta.
  const filters = useMemo(() => {
    const broken = blockingFilterIssues(spec)
    return spec.filters.filter(
      (f) => !broken.has(f.id) && f.targets.some((x) => x.component_id === component.id),
    )
  }, [spec, component.id])
  const preview = usePreviewComponent(
    component,
    filters,
    valuesFor({ filters }, component.id, values),
    ready,
  )
  const name = component.title || component.id
  const incomplete = component.type !== 'text' && !ready

  return (
    <ChartWidget
      component={component}
      result={ready ? preview.data : undefined}
      loading={ready && preview.isPending}
      fetching={ready && preview.isFetching && !preview.isPending}
      error={preview.error}
      notice={incomplete ? t('dashboards.editor.incompleteShort') : undefined}
      actions={
        <>
          <ActionIcon
            variant="subtle"
            size="sm"
            className="cm-drag-handle"
            aria-label={t('dashboards.editor.move', { name })}
            style={{ cursor: 'grab' }}
          >
            <IconGripVertical size={16} />
          </ActionIcon>
          <ActionIcon
            variant="subtle"
            size="sm"
            aria-label={t('dashboards.editor.duplicate', { name })}
            onClick={onDuplicate}
          >
            <IconCopy size={16} />
          </ActionIcon>
          <ActionIcon
            variant="subtle"
            size="sm"
            color="red"
            aria-label={t('dashboards.editor.remove', { name })}
            onClick={onRemove}
          >
            <IconTrash size={16} />
          </ActionIcon>
        </>
      }
    />
  )
}

function SettingsModal({
  opened,
  draft,
  onClose,
  onChange,
}: {
  opened: boolean
  draft: Draft
  onClose: () => void
  onChange: (patch: Partial<Draft>) => void
}) {
  const { t } = useTranslation()
  return (
    <Modal opened={opened} onClose={onClose} title={t('dashboards.editor.settings')}>
      {/* El formulario se monta al abrir: parte siempre de los valores actuales. */}
      {opened && <SettingsForm draft={draft} onClose={onClose} onChange={onChange} />}
    </Modal>
  )
}

function SettingsForm({
  draft,
  onClose,
  onChange,
}: {
  draft: Draft
  onClose: () => void
  onChange: (patch: Partial<Draft>) => void
}) {
  const { t } = useTranslation()
  const [name, setName] = useState(draft.name)
  const [description, setDescription] = useState(draft.description ?? '')
  const [rowHeight, setRowHeight] = useState<number>(draft.spec.row_height)

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        onChange({
          name: name.trim(),
          description: description.trim() || null,
          spec: { ...draft.spec, row_height: rowHeight },
        })
        onClose()
      }}
    >
      <Stack>
        <TextInput
          label={t('dashboards.name')}
          required
          maxLength={200}
          value={name}
          onChange={(e) => setName(e.currentTarget.value)}
        />
        <Textarea
          label={t('dashboards.description')}
          maxLength={1000}
          value={description}
          onChange={(e) => setDescription(e.currentTarget.value)}
        />
        <NumberInput
          label={t('dashboards.editor.rowHeight')}
          min={20}
          max={200}
          value={rowHeight}
          onChange={(v) => typeof v === 'number' && setRowHeight(v)}
        />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" disabled={!name.trim()}>
            {t('dashboards.editor.apply')}
          </Button>
        </Group>
      </Stack>
    </form>
  )
}
