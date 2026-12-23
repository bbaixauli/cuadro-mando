import {
  ActionIcon,
  Alert,
  Button,
  Divider,
  Group,
  MultiSelect,
  NumberInput,
  Select,
  Stack,
  Switch,
  Text,
  Textarea,
  TextInput,
} from '@mantine/core'
import { IconPlus, IconTrash } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import type { DashboardComponent } from '../../../api/dashboards'
import type { Dataset } from '../../../api/datasets'
import {
  changeType,
  COMPONENT_TYPES,
  type ComponentData,
  componentIssues,
  DIMENSIONS,
  emptyData,
  type Measure,
  measureAlias,
} from './model'

export type Change = (update: (c: DashboardComponent) => DashboardComponent, group?: string) => void

const FUNCS: Measure['func'][] = ['count', 'count_distinct', 'sum', 'avg', 'min', 'max']
/** Formatos ofrecidos y su clave de traducción (i18next usa «:» como separador). */
const FORMATS = [
  ['number:0', 'number0'],
  ['number:2', 'number2'],
  ['percent:1', 'percent1'],
  ['currency:EUR', 'currencyEUR'],
  ['date', 'date'],
  ['datetime', 'datetime'],
  ['text', 'text'],
] as const

/** Panel de configuración del componente seleccionado. */
export function ComponentConfig({
  component,
  datasets,
  onChange,
}: {
  component: DashboardComponent
  datasets: Dataset[]
  onChange: Change
}) {
  const { t } = useTranslation()
  const id = component.id
  const data = component.data
  const dataset = data ? datasets.find((d) => d.id === data.dataset_id) : undefined
  const columns = (dataset?.columns ?? []).map((c) => ({
    value: c.name,
    label: c.label ? `${c.label} (${c.name})` : c.name,
  }))
  const issues = componentIssues(component)
  const setData = (patch: Partial<ComponentData>, group?: string) =>
    onChange((c) => ({ ...c, data: { ...(c.data ?? emptyData()), ...patch } }), group)
  const setOption = (name: string, value: unknown) =>
    onChange((c) => ({ ...c, options: { ...c.options, [name]: value } }))
  const options = component.options as Record<string, unknown>

  return (
    <Stack gap="sm">
      <Select
        label={t('dashboards.editor.type')}
        data={COMPONENT_TYPES.map((type) => ({
          value: type,
          label: t(`dashboards.types.${type}`),
        }))}
        value={component.type}
        allowDeselect={false}
        onChange={(v) => v && onChange((c) => changeType(c, v as DashboardComponent['type']))}
      />
      <TextInput
        label={t('dashboards.editor.componentTitle')}
        value={component.title ?? ''}
        maxLength={200}
        onChange={(e) => {
          const title = e.currentTarget.value
          onChange((c) => ({ ...c, title: title || null }), `${id}:title`)
        }}
      />

      {component.type === 'text' ? (
        <Textarea
          label={t('dashboards.editor.text')}
          description={t('dashboards.editor.textHelp')}
          autosize
          minRows={6}
          maxRows={20}
          value={component.text ?? ''}
          onChange={(e) => {
            const text = e.currentTarget.value
            onChange((c) => ({ ...c, text }), `${id}:text`)
          }}
        />
      ) : (
        data && (
          <>
            <Select
              label={t('dashboards.editor.dataset')}
              placeholder={t('dashboards.editor.chooseDataset')}
              searchable
              data={datasets.map((d) => ({
                value: String(d.id),
                label: d.name,
                disabled: !d.columns.length,
              }))}
              value={data.dataset_id ? String(data.dataset_id) : null}
              onChange={(v) =>
                // Otro dataset: las columnas elegidas ya no valen.
                setData({
                  dataset_id: v ? Number(v) : 0,
                  dimensions: [],
                  columns: [],
                  sort: [],
                  filters: [],
                  measures: component.type === 'table' ? [] : emptyData().measures,
                })
              }
            />
            {dataset && (
              <DataFields component={component} data={data} columns={columns} setData={setData} />
            )}
          </>
        )
      )}

      {(component.type === 'bar' || component.type === 'line' || component.type === 'area') && (
        <Switch
          label={t('dashboards.editor.stacked')}
          checked={Boolean(options.stacked)}
          onChange={(e) => setOption('stacked', e.currentTarget.checked)}
        />
      )}
      {component.type === 'bar' && (
        <Switch
          label={t('dashboards.editor.horizontal')}
          checked={Boolean(options.horizontal)}
          onChange={(e) => setOption('horizontal', e.currentTarget.checked)}
        />
      )}
      {component.type === 'pie' && (
        <Switch
          label={t('dashboards.editor.donut')}
          checked={Boolean(options.donut)}
          onChange={(e) => setOption('donut', e.currentTarget.checked)}
        />
      )}
      {component.type === 'kpi' && (
        <Switch
          label={t('dashboards.editor.upIsGood')}
          checked={options.up_is_good !== false}
          onChange={(e) => setOption('up_is_good', e.currentTarget.checked)}
        />
      )}

      {issues.length > 0 && (
        <Alert color="yellow" title={t('dashboards.editor.incomplete')}>
          <Stack gap={2}>
            {issues.map((issue) => (
              <Text key={issue} size="sm">
                {t(`dashboards.editor.issues.${issue}`)}
              </Text>
            ))}
          </Stack>
        </Alert>
      )}
    </Stack>
  )
}

function DataFields({
  component,
  data,
  columns,
  setData,
}: {
  component: DashboardComponent
  data: ComponentData
  columns: { value: string; label: string }[]
  setData: (patch: Partial<ComponentData>, group?: string) => void
}) {
  const { t } = useTranslation()
  const id = component.id
  const type = component.type as keyof typeof DIMENSIONS
  const [, maxDims] = DIMENSIONS[type]
  const isTable = component.type === 'table'
  const setMeasure = (index: number, patch: Partial<Measure>, group?: string) =>
    setData(
      { measures: data.measures.map((m, i) => (i === index ? { ...m, ...patch } : m)) },
      group,
    )
  const sortable = [
    ...data.dimensions.map((d) => ({
      value: d,
      label: columns.find((c) => c.value === d)?.label ?? d,
    })),
    ...data.measures.map((m, i) => ({
      value: measureAlias(i),
      label: m.label || `${t(`dashboards.funcs.${m.func}`)} ${m.column ?? ''}`.trim(),
    })),
    ...(data.measures.length ? [] : columns),
  ]
  const sort = data.sort[0]

  return (
    <>
      <MultiSelect
        label={t('dashboards.editor.dimensions')}
        description={t(`dashboards.editor.dimensionsHelp.${type}`)}
        data={columns}
        value={data.dimensions}
        maxValues={maxDims}
        searchable
        onChange={(dimensions) => setData({ dimensions, sort: [] })}
      />

      <Divider label={t('dashboards.editor.measures')} labelPosition="left" />
      {data.measures.map((m, i) => (
        <Stack key={i} gap={4} p="xs" bd="1px solid var(--mantine-color-default-border)" bdrs="sm">
          <Group gap="xs" wrap="nowrap" align="flex-end">
            <Select
              label={t('dashboards.editor.func')}
              aria-label={t('dashboards.editor.funcN', { n: i + 1 })}
              data={FUNCS.map((f) => ({ value: f, label: t(`dashboards.funcs.${f}`) }))}
              value={m.func}
              allowDeselect={false}
              onChange={(v) => v && setMeasure(i, { func: v as Measure['func'] })}
              style={{ flex: 1 }}
            />
            <ActionIcon
              variant="subtle"
              color="red"
              aria-label={t('dashboards.editor.removeMeasure', { n: i + 1 })}
              onClick={() =>
                setData({ measures: data.measures.filter((_, j) => j !== i), sort: [] })
              }
              mb={4}
            >
              <IconTrash size={16} />
            </ActionIcon>
          </Group>
          <Select
            label={t('dashboards.editor.column')}
            aria-label={t('dashboards.editor.columnN', { n: i + 1 })}
            placeholder={m.func === 'count' ? t('dashboards.editor.allRows') : undefined}
            data={columns}
            value={m.column ?? null}
            clearable={m.func === 'count'}
            searchable
            onChange={(v) => setMeasure(i, { column: v })}
          />
          <Group gap="xs" grow>
            <TextInput
              label={t('dashboards.editor.label')}
              aria-label={t('dashboards.editor.labelN', { n: i + 1 })}
              value={m.label ?? ''}
              maxLength={200}
              onChange={(e) => {
                const label = e.currentTarget.value
                setMeasure(i, { label: label || null }, `${id}:measure:${i}:label`)
              }}
            />
            <Select
              label={t('dashboards.editor.format')}
              aria-label={t('dashboards.editor.formatN', { n: i + 1 })}
              data={FORMATS.map(([value, key]) => ({
                value,
                label: t(`dashboards.formats.${key}`),
              }))}
              value={m.format ?? null}
              clearable
              placeholder={t('dashboards.formats.auto')}
              onChange={(v) => setMeasure(i, { format: v })}
            />
          </Group>
        </Stack>
      ))}
      {data.measures.length < 10 && !(isTable && data.columns.length) && (
        <Button
          variant="subtle"
          size="xs"
          leftSection={<IconPlus size={14} />}
          onClick={() =>
            setData({ measures: [...data.measures, ...emptyData().measures], columns: [] })
          }
        >
          {t('dashboards.editor.addMeasure')}
        </Button>
      )}

      {isTable && !data.measures.length && (
        <MultiSelect
          label={t('dashboards.editor.columns')}
          description={t('dashboards.editor.columnsHelp')}
          data={columns}
          value={data.columns}
          searchable
          onChange={(selected) => setData({ columns: selected })}
        />
      )}

      <Group gap="xs" align="flex-end" grow>
        <Select
          label={t('dashboards.editor.sortBy')}
          data={sortable}
          value={sort?.column ?? null}
          clearable
          placeholder={t('dashboards.editor.defaultSort')}
          onChange={(v) => setData({ sort: v ? [{ column: v, desc: sort?.desc ?? true }] : [] })}
        />
        <Switch
          label={t('dashboards.editor.descending')}
          disabled={!sort}
          checked={sort?.desc ?? false}
          onChange={(e) => {
            const desc = e.currentTarget.checked
            if (sort) setData({ sort: [{ column: sort.column, desc }] })
          }}
          mb={8}
        />
      </Group>
      <NumberInput
        label={t('dashboards.editor.limit')}
        min={1}
        max={10000}
        value={data.limit}
        onChange={(v) => typeof v === 'number' && setData({ limit: v }, `${id}:limit`)}
      />
    </>
  )
}
