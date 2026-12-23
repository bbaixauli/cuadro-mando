import {
  ActionIcon,
  Alert,
  Button,
  Divider,
  Group,
  Menu,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Text,
  TextInput,
} from '@mantine/core'
import { IconPlus, IconTrash } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import type { DashboardSpec, GlobalFilter, ValuesSource } from '../../../api/dashboards'
import type { Dataset } from '../../../api/datasets'
import { useTable, useTables } from '../../../api/tables'
import { FilterControl } from '../filters/FilterBar'
import { normalize } from '../filters/values'
import {
  addFilter,
  changeFilterType,
  FILTER_TYPES,
  type FilterType,
  filterIssues,
  MAX_FILTERS,
  removeFilter,
  setTarget,
  suggestTargets,
  updateFilter,
} from './model'

type ChangeSpec = (update: (s: DashboardSpec) => DashboardSpec, group?: string) => void

const DATE_TYPES = new Set(['date', 'datetime'])
const NUMBER_TYPES = new Set(['integer', 'number', 'decimal'])

/** Columnas de un dataset que admite cada tipo de filtro. */
function columnsFor(type: FilterType, dataset: Dataset | undefined) {
  const columns = dataset?.columns ?? []
  const fits =
    type === 'date_range'
      ? columns.filter((c) => DATE_TYPES.has(c.type))
      : type === 'number_range'
        ? columns.filter((c) => NUMBER_TYPES.has(c.type))
        : columns
  return fits.map((c) => ({ value: c.name, label: c.label ? `${c.label} (${c.name})` : c.name }))
}

/** Configuración de los filtros globales: tipo, origen de valores, enlaces y valor inicial. */
export function FiltersConfig({
  spec,
  datasets,
  onChange,
}: {
  spec: DashboardSpec
  datasets: Dataset[]
  onChange: ChangeSpec
}) {
  const { t } = useTranslation()
  const add = (type: FilterType) =>
    onChange((s) => addFilter(s, type, t(`dashboards.filterTypes.${type}`), datasets).spec)

  return (
    <Stack gap="sm">
      <Text size="sm" c="dimmed">
        {t('dashboards.filters.help')}
      </Text>
      {spec.filters.map((f) => (
        <FilterCard
          key={f.id}
          filter={f}
          spec={spec}
          datasets={datasets}
          onChange={(update, group) => onChange((s) => updateFilter(s, f.id, update), group)}
          onRemove={() => onChange((s) => removeFilter(s, f.id))}
        />
      ))}
      <Menu position="bottom-start">
        <Menu.Target>
          <Button
            variant="light"
            leftSection={<IconPlus size={16} />}
            disabled={spec.filters.length >= MAX_FILTERS}
          >
            {t('dashboards.filters.add')}
          </Button>
        </Menu.Target>
        <Menu.Dropdown>
          {FILTER_TYPES.map((type) => (
            <Menu.Item key={type} onClick={() => add(type)}>
              {t(`dashboards.filterTypes.${type}`)}
            </Menu.Item>
          ))}
        </Menu.Dropdown>
      </Menu>
    </Stack>
  )
}

type ChangeFilter = (update: (f: GlobalFilter) => GlobalFilter, group?: string) => void

function FilterCard({
  filter,
  spec,
  datasets,
  onChange,
  onRemove,
}: {
  filter: GlobalFilter
  spec: DashboardSpec
  datasets: Dataset[]
  onChange: ChangeFilter
  onRemove: () => void
}) {
  const { t } = useTranslation()
  const issues = filterIssues(filter)
  const withData = spec.components.filter((c) => c.data)

  return (
    <Paper withBorder p="sm" component="fieldset" aria-label={filter.label || filter.id}>
      <Stack gap="xs">
        <Group gap="xs" align="flex-end" wrap="nowrap">
          <TextInput
            label={t('dashboards.filters.label')}
            style={{ flex: 1 }}
            maxLength={200}
            value={filter.label}
            error={issues.includes('label') ? t('dashboards.filters.labelRequired') : undefined}
            onChange={(e) => {
              const label = e.currentTarget.value
              onChange((f) => ({ ...f, label }), `filter:${filter.id}:label`)
            }}
          />
          <ActionIcon
            variant="subtle"
            color="red"
            size="lg"
            aria-label={t('dashboards.filters.remove', { name: filter.label || filter.id })}
            onClick={onRemove}
          >
            <IconTrash size={16} />
          </ActionIcon>
        </Group>
        <Select
          label={t('dashboards.filters.type')}
          allowDeselect={false}
          data={FILTER_TYPES.map((type) => ({
            value: type,
            label: t(`dashboards.filterTypes.${type}`),
          }))}
          value={filter.type}
          onChange={(v) => v && onChange((f) => changeFilterType(f, v as FilterType))}
        />

        {filter.type === 'values' && (
          <SourceConfig
            source={filter.source ?? null}
            datasets={datasets}
            missing={issues.includes('source')}
            onChange={(source) =>
              // Con origen nuevo, el valor inicial ya no vale; se enlaza lo evidente.
              onChange((f) => suggestTargets(spec, { ...f, source, default: null }, datasets))
            }
          />
        )}

        <Divider label={t('dashboards.filters.targets')} labelPosition="left" />
        {withData.length === 0 && (
          <Text size="sm" c="dimmed">
            {t('dashboards.filters.noComponents')}
          </Text>
        )}
        {withData.map((c) => {
          const dataset = datasets.find((d) => d.id === c.data?.dataset_id)
          const target = filter.targets.find((x) => x.component_id === c.id)
          return (
            <Select
              key={c.id}
              size="xs"
              label={c.title || c.id}
              placeholder={t('dashboards.filters.notApplied')}
              clearable
              data={columnsFor(filter.type, dataset)}
              value={target?.column ?? null}
              onChange={(column) => onChange((f) => setTarget(f, c.id, column))}
            />
          )
        })}
        {issues.includes('targets') && withData.length > 0 && (
          <Text size="xs" c="yellow.8">
            {t('dashboards.filters.noTargets')}
          </Text>
        )}

        <Divider label={t('dashboards.filters.default')} labelPosition="left" />
        {filter.type === 'values' && issues.includes('source') ? (
          <Text size="sm" c="dimmed">
            {t('dashboards.filters.sourceFirst')}
          </Text>
        ) : (
          <FilterControl
            filter={{
              ...filter,
              label: t('dashboards.filters.defaultOf', { label: filter.label }),
            }}
            value={normalize(filter.type, filter.default)}
            origin={filter.source ? { source: filter.source } : null}
            onChange={(value) =>
              onChange((f) => ({ ...f, default: value }), `filter:${filter.id}:default`)
            }
          />
        )}
      </Stack>
    </Paper>
  )
}

/** Origen de las opciones de un filtro de valores: columna de un dataset o tabla interna. */
function SourceConfig({
  source,
  datasets,
  missing,
  onChange,
}: {
  source: ValuesSource | null
  datasets: Dataset[]
  missing: boolean
  onChange: (source: ValuesSource) => void
}) {
  const { t } = useTranslation()
  const kind = source && 'table_id' in source ? 'table' : 'dataset'
  const tables = useTables()
  const table = useTable(source?.table_id ?? 0, Boolean(source?.table_id))
  const dataset = datasets.find((d) => d.id === source?.dataset_id)
  const tableColumns = (table.data?.columns ?? []).map((c) => ({
    value: c.name,
    label: c.label ? `${c.label} (${c.name})` : c.name,
  }))

  return (
    <Stack gap="xs">
      <SegmentedControl
        size="xs"
        value={kind}
        aria-label={t('dashboards.filters.source')}
        data={[
          { value: 'dataset', label: t('dashboards.filters.fromDataset') },
          { value: 'table', label: t('dashboards.filters.fromTable') },
        ]}
        onChange={(v) => onChange(v === 'table' ? { table_id: null } : { dataset_id: null })}
      />
      {kind === 'dataset' ? (
        <Group gap="xs" grow>
          <Select
            label={t('dashboards.editor.dataset')}
            searchable
            data={datasets.map((d) => ({ value: String(d.id), label: d.name }))}
            value={source?.dataset_id ? String(source.dataset_id) : null}
            onChange={(v) => onChange({ dataset_id: v ? Number(v) : null, column: null })}
          />
          <Select
            label={t('dashboards.filters.column')}
            searchable
            disabled={!dataset}
            data={columnsFor('values', dataset)}
            value={source?.column ?? null}
            onChange={(column) => onChange({ dataset_id: source?.dataset_id ?? null, column })}
          />
        </Group>
      ) : (
        <>
          <Select
            label={t('dashboards.filters.table')}
            searchable
            data={(tables.data ?? []).map((x) => ({ value: String(x.id), label: x.name }))}
            value={source?.table_id ? String(source.table_id) : null}
            onChange={(v) => onChange({ table_id: v ? Number(v) : null })}
          />
          <Group gap="xs" grow>
            <Select
              label={t('dashboards.filters.valueColumn')}
              disabled={!table.data}
              data={tableColumns}
              value={source?.value_column ?? null}
              onChange={(value_column) => onChange({ ...source, value_column })}
            />
            <Select
              label={t('dashboards.filters.labelColumn')}
              clearable
              disabled={!table.data}
              data={tableColumns}
              value={source?.label_column ?? null}
              onChange={(label_column) => onChange({ ...source, label_column })}
            />
          </Group>
        </>
      )}
      {missing && (
        <Alert color="yellow" p="xs">
          {t('dashboards.filters.sourceRequired')}
        </Alert>
      )}
    </Stack>
  )
}
