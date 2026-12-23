import { Button, Group, MultiSelect, NumberInput, Paper, Select, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { IconRestore } from '@tabler/icons-react'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { type GlobalFilter, type OptionsOrigin, useFilterOptions } from '../../../api/dashboards'
import { formatValue } from '../../../charts/format'
import {
  DATE_PRESETS,
  type DatePreset,
  type DateValue,
  DEFAULT_LAST_DAYS,
  type FilterValue,
  type FilterValues,
  type NumberRange,
  optionKey,
  presetRange,
} from './values'

/** Barra de filtros globales, encima de los componentes del cuadro de mando. */
export function FilterBar({
  filters,
  values,
  onChange,
  origin,
  onReset,
}: {
  filters: readonly GlobalFilter[]
  values: FilterValues
  onChange: (id: string, value: FilterValue) => void
  /** De dónde salen las opciones de cada filtro de valores. */
  origin: (filter: GlobalFilter) => OptionsOrigin | null
  /** Vuelve a los valores iniciales; sin él (o sin cambios) no se ofrece. */
  onReset?: () => void
}) {
  const { t } = useTranslation()
  if (!filters.length) return null
  return (
    <Paper withBorder p="sm" component="section" aria-label={t('dashboards.filters.bar')}>
      <Group align="flex-end" gap="md">
        {filters.map((f) => (
          <FilterControl
            key={f.id}
            filter={f}
            value={values[f.id] ?? null}
            onChange={(value) => onChange(f.id, value)}
            origin={origin(f)}
          />
        ))}
        {onReset && (
          <Button variant="subtle" leftSection={<IconRestore size={16} />} onClick={onReset}>
            {t('dashboards.filters.reset')}
          </Button>
        )}
      </Group>
    </Paper>
  )
}

/** El control de un filtro según su tipo (también para elegir su valor inicial en el editor). */
export function FilterControl({
  filter,
  value,
  onChange,
  origin,
}: {
  filter: GlobalFilter
  value: FilterValue
  onChange: (value: FilterValue) => void
  origin: OptionsOrigin | null
}) {
  switch (filter.type) {
    case 'date_range':
      return (
        <DateFilter label={filter.label} value={value as DateValue | null} onChange={onChange} />
      )
    case 'values':
      return (
        <ValuesFilter
          label={filter.label}
          value={Array.isArray(value) ? value : []}
          onChange={(list) => onChange(list.length ? list : null)}
          origin={origin}
        />
      )
    case 'number_range':
      return (
        // Se reinicia si el valor cambia desde fuera (al restablecer).
        <NumberRangeFilter
          key={JSON.stringify(value)}
          label={filter.label}
          value={(value as NumberRange | null) ?? {}}
          onChange={onChange}
        />
      )
  }
}

const CUSTOM = 'custom'
const ALL = 'all'

function DateFilter({
  label,
  value,
  onChange,
}: {
  label: string
  value: DateValue | null
  onChange: (value: DateValue | null) => void
}) {
  const { t } = useTranslation()
  const [today] = useState(() => new Date())
  const presetValue = value && 'preset' in value ? value : null
  const preset = presetValue?.preset ?? null
  const mode = preset ?? (value ? CUSTOM : ALL)
  const range = presetValue ? presetRange(presetValue.preset, today, presetValue.n) : null
  const custom = value && !('preset' in value) ? value : null

  return (
    <Group gap="xs" align="flex-end" wrap="nowrap">
      <Select
        label={label}
        w={190}
        allowDeselect={false}
        value={mode}
        data={[
          { value: ALL, label: t('dashboards.filters.allDates') },
          ...DATE_PRESETS.map((p) => ({ value: p, label: t(`dashboards.presets.${p}`) })),
          { value: CUSTOM, label: t('dashboards.filters.custom') },
        ]}
        description={
          range
            ? t('dashboards.filters.range', {
                from: formatValue(range[0], 'date'),
                to: formatValue(range[1], 'date'),
              })
            : undefined
        }
        inputWrapperOrder={['label', 'input', 'description']}
        onChange={(v) => {
          if (!v || v === ALL) onChange(null)
          else if (v === CUSTOM) onChange({ from: range?.[0] ?? null, to: range?.[1] ?? null })
          else if (v === 'last_n_days') onChange({ preset: v, n: DEFAULT_LAST_DAYS })
          else onChange({ preset: v as DatePreset })
        }}
      />
      {preset === 'last_n_days' && (
        <NumberInput
          aria-label={t('dashboards.filters.days', { label })}
          w={80}
          min={1}
          max={36600}
          allowDecimal={false}
          value={presetValue?.n ?? DEFAULT_LAST_DAYS}
          onChange={(n) =>
            typeof n === 'number' && n >= 1 && onChange({ preset: 'last_n_days', n })
          }
          mb={range ? 22 : 0}
        />
      )}
      {custom && (
        <>
          <TextInput
            type="date"
            label={t('dashboards.filters.from')}
            aria-label={t('dashboards.filters.fromOf', { label })}
            value={custom.from ?? ''}
            max={custom.to ?? undefined}
            onChange={(e) => onChange({ ...custom, from: e.currentTarget.value || null })}
          />
          <TextInput
            type="date"
            label={t('dashboards.filters.to')}
            aria-label={t('dashboards.filters.toOf', { label })}
            value={custom.to ?? ''}
            min={custom.from ?? undefined}
            onChange={(e) => onChange({ ...custom, to: e.currentTarget.value || null })}
          />
        </>
      )}
    </Group>
  )
}

const MORE = '__more__'

function ValuesFilter({
  label,
  value,
  onChange,
  origin,
}: {
  label: string
  value: unknown[]
  onChange: (value: unknown[]) => void
  origin: OptionsOrigin | null
}) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const [q] = useDebouncedValue(search.trim(), 250)
  const options = useFilterOptions(origin ?? { source: {} }, q, origin !== null)
  // Etiquetas de lo elegido, para mostrarlas aunque la búsqueda actual no lo incluya.
  const [picked, setPicked] = useState<Record<string, string>>({})
  const valueType = options.data?.value_type ?? null

  const { data, byKey } = useMemo(() => {
    const known = new Map<string, { value: unknown; label: string }>()
    for (const o of options.data?.options ?? []) {
      known.set(optionKey(o.value), {
        value: o.value,
        label: o.label ?? formatValue(o.value, null, valueType),
      })
    }
    for (const v of value) {
      const k = optionKey(v)
      if (!known.has(k)) known.set(k, { value: v, label: picked[k] ?? formatValue(v, null, null) })
    }
    const items: { value: string; label: string; disabled?: boolean }[] = [...known].map(
      ([k, o]) => ({ value: k, label: o.label }),
    )
    if (options.data?.truncated)
      items.push({ value: MORE, label: t('dashboards.filters.more'), disabled: true })
    return { data: items, byKey: known }
  }, [options.data, value, picked, valueType, t])

  return (
    <MultiSelect
      label={label}
      w={260}
      searchable
      clearable
      searchValue={search}
      onSearchChange={setSearch}
      // El servidor ya filtra por `q` (valor o etiqueta).
      filter={({ options: all }) => all}
      placeholder={value.length ? undefined : t('dashboards.filters.any')}
      nothingFoundMessage={
        options.isFetching ? t('explorer.loading') : t('dashboards.filters.noOptions')
      }
      error={options.error ? t('dashboards.filters.optionsError') : undefined}
      data={data}
      value={value.map(optionKey)}
      onChange={(keys) => {
        const labels = { ...picked }
        for (const k of keys) {
          const o = byKey.get(k)
          if (o) labels[k] = o.label
        }
        setPicked(labels)
        onChange(keys.flatMap((k) => (byKey.has(k) ? [byKey.get(k)!.value] : [])))
      }}
      maxDropdownHeight={280}
      comboboxProps={{ withinPortal: true }}
    />
  )
}

function NumberRangeFilter({
  label,
  value,
  onChange,
}: {
  label: string
  value: NumberRange
  onChange: (value: NumberRange | null) => void
}) {
  const { t } = useTranslation()
  const [min, setMin] = useState<number | string>(value.min ?? '')
  const [max, setMax] = useState<number | string>(value.max ?? '')
  // Se aplica al salir del campo o con Intro, no en cada tecla.
  const commit = () => {
    const toNumber = (v: number | string) => (typeof v === 'number' ? v : null)
    const next = { min: toNumber(min), max: toNumber(max) }
    if (next.min === (value.min ?? null) && next.max === (value.max ?? null)) return
    onChange(next.min === null && next.max === null ? null : next)
  }
  const keys = {
    onBlur: commit,
    onKeyDown: (e: React.KeyboardEvent) => e.key === 'Enter' && commit(),
  }
  return (
    <Group gap={4} align="flex-end" wrap="nowrap">
      <NumberInput
        label={label}
        aria-label={t('dashboards.filters.minOf', { label })}
        placeholder={t('dashboards.filters.min')}
        w={110}
        value={min}
        onChange={setMin}
        {...keys}
      />
      <NumberInput
        aria-label={t('dashboards.filters.maxOf', { label })}
        placeholder={t('dashboards.filters.max')}
        w={110}
        value={max}
        onChange={setMax}
        {...keys}
      />
    </Group>
  )
}
