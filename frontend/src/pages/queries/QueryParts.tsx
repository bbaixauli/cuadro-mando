import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Group,
  NumberInput,
  ScrollArea,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  TagsInput,
  Text,
  TextInput,
} from '@mantine/core'
import { IconPlayerPlay, IconPlus, IconTrash } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import {
  type ColumnMeta,
  PARAM_TYPES,
  type ParameterDef,
  type ParamType,
  type PreviewResult,
} from '../../api/savedQueries'
import { useTable, useTables } from '../../api/tables'
import { fromJson, toJson, type Values } from './queryValues'

// --- Parámetros ---------------------------------------------------------------------------------

interface ParametersProps {
  parameters: ParameterDef[]
  onChange: (parameters: ParameterDef[]) => void
  readOnly: boolean
}

export function ParametersEditor({ parameters, onChange, readOnly }: ParametersProps) {
  const { t } = useTranslation()
  const update = (index: number, change: Partial<ParameterDef>) =>
    onChange(parameters.map((p, i) => (i === index ? { ...p, ...change } : p)))

  return (
    <Stack>
      {parameters.length === 0 && (
        <Text size="sm" c="dimmed">
          {t('queries.parameters.empty')}
        </Text>
      )}
      {parameters.map((param, index) => {
        const type = param.type ?? 'string'
        const choices = param.choices?.map((c) => fromJson(c.value)) ?? []
        return (
          <Card key={index} withBorder padding="sm">
            <SimpleGrid cols={{ base: 1, sm: 3 }}>
              <TextInput
                label={t('queries.parameters.name')}
                value={param.name}
                onChange={(e) => update(index, { name: e.currentTarget.value })}
                readOnly={readOnly}
                required
              />
              <TextInput
                label={t('queries.parameters.label')}
                value={param.label ?? ''}
                onChange={(e) => update(index, { label: e.currentTarget.value || null })}
                readOnly={readOnly}
              />
              <Select
                label={t('queries.parameters.type')}
                data={PARAM_TYPES.map((v) => ({
                  value: v,
                  label: t(`queries.parameters.types.${v}`),
                }))}
                value={type}
                onChange={(v) =>
                  v && update(index, { type: v as ParamType, default: null, choices: null })
                }
                allowDeselect={false}
                readOnly={readOnly}
              />
              <ValueInput
                label={t('queries.parameters.default')}
                type={type}
                choices={choices.length ? choices : undefined}
                value={fromJson(param.default)}
                onChange={(v) => update(index, { default: toJson(type, v) })}
                readOnly={readOnly}
              />
              <Stack gap={4}>
                <SegmentedControl
                  size="xs"
                  aria-label={t('queries.parameters.choicesSource')}
                  data={[
                    { value: 'list', label: t('queries.parameters.choicesList') },
                    { value: 'table', label: t('queries.parameters.choicesTable') },
                  ]}
                  value={param.choices_from ? 'table' : 'list'}
                  onChange={(v) =>
                    update(
                      index,
                      v === 'table'
                        ? { choices: null, choices_from: { table_id: 0, value_column: '' } }
                        : { choices_from: null, choices: null },
                    )
                  }
                  disabled={readOnly || type === 'boolean'}
                />
                {param.choices_from ? (
                  <TableChoices
                    source={param.choices_from}
                    onChange={(choices_from) => update(index, { choices_from, default: null })}
                    readOnly={readOnly}
                  />
                ) : (
                  <TagsInput
                    label={t('queries.parameters.choices')}
                    description={t('queries.parameters.choicesHelp')}
                    value={choices}
                    onChange={(values) =>
                      update(index, {
                        choices: values.length
                          ? values.map((v) => ({ value: toJson(type, v) }))
                          : null,
                      })
                    }
                    readOnly={readOnly}
                    disabled={type === 'boolean'}
                  />
                )}
              </Stack>
              <Group justify="space-between" align="end">
                <Switch
                  label={t('queries.parameters.required')}
                  checked={param.required ?? true}
                  onChange={(e) => update(index, { required: e.currentTarget.checked })}
                  disabled={readOnly}
                />
                {!readOnly && (
                  <ActionIcon
                    color="red"
                    variant="subtle"
                    aria-label={t('queries.parameters.remove', { name: param.name })}
                    onClick={() => onChange(parameters.filter((_, i) => i !== index))}
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                )}
              </Group>
            </SimpleGrid>
          </Card>
        )
      })}
      {!readOnly && (
        <Group>
          <Button
            variant="light"
            leftSection={<IconPlus size={16} />}
            onClick={() => onChange([...parameters, { name: '', type: 'string', required: true }])}
          >
            {t('queries.parameters.add')}
          </Button>
        </Group>
      )}
    </Stack>
  )
}

type ChoicesFrom = NonNullable<ParameterDef['choices_from']>

/** Lista de valores desde una tabla interna: tabla, columna de valor y columna de etiqueta. */
function TableChoices({
  source,
  onChange,
  readOnly,
}: {
  source: ChoicesFrom
  onChange: (source: ChoicesFrom) => void
  readOnly: boolean
}) {
  const { t } = useTranslation()
  const tables = useTables()
  const table = useTable(source.table_id, source.table_id > 0)
  const columns =
    table.data?.columns.map((c) => ({ value: c.name, label: c.label || c.name })) ?? []
  return (
    <>
      <Select
        label={t('queries.parameters.choicesTableName')}
        data={(tables.data ?? []).map((x) => ({ value: String(x.id), label: x.name }))}
        value={source.table_id > 0 ? String(source.table_id) : null}
        onChange={(v) =>
          onChange({ table_id: v ? Number(v) : 0, value_column: '', label_column: null })
        }
        readOnly={readOnly}
        searchable
      />
      <Group grow gap="xs">
        <Select
          label={t('queries.parameters.choicesValue')}
          data={columns}
          value={source.value_column || null}
          onChange={(v) => onChange({ ...source, value_column: v ?? '' })}
          readOnly={readOnly}
        />
        <Select
          label={t('queries.parameters.choicesLabel')}
          data={columns}
          value={source.label_column ?? null}
          onChange={(v) => onChange({ ...source, label_column: v })}
          readOnly={readOnly}
          clearable
        />
      </Group>
    </>
  )
}

interface ValueInputProps {
  label: string
  type: ParamType
  value: string
  onChange: (value: string) => void
  choices?: string[]
  readOnly?: boolean
  required?: boolean
  /** Error de validación que se muestra bajo el campo. */
  error?: string | null
}

/** Campo para el valor de un parámetro según su tipo. */
export function ValueInput({
  label,
  type,
  value,
  onChange,
  choices,
  readOnly,
  required,
  error,
}: ValueInputProps) {
  const { t } = useTranslation()
  if (choices || type === 'boolean') {
    const data = choices ?? ['true', 'false']
    return (
      <Select
        label={label}
        data={data.map((v) => ({
          value: v,
          label:
            type !== 'boolean'
              ? v
              : v === 'true'
                ? t('queries.parameters.yes')
                : t('queries.parameters.no'),
        }))}
        value={value || null}
        onChange={(v) => onChange(v ?? '')}
        readOnly={readOnly}
        required={required}
        clearable={!required}
        error={error}
      />
    )
  }
  const inputType = { date: 'date', datetime: 'datetime-local' }[type as string] ?? 'text'
  return (
    <TextInput
      label={label}
      type={inputType}
      inputMode={type === 'integer' || type === 'number' ? 'decimal' : undefined}
      value={value}
      onChange={(e) => onChange(e.currentTarget.value)}
      readOnly={readOnly}
      required={required}
      error={error}
    />
  )
}

// --- Columnas -----------------------------------------------------------------------------------

const FORMATS = [
  { value: 'text', key: 'text' },
  { value: 'number', key: 'number' },
  { value: 'number:0', key: 'number0' },
  { value: 'number:2', key: 'number2' },
  { value: 'percent', key: 'percent' },
  { value: 'percent:1', key: 'percent1' },
  { value: 'currency:EUR', key: 'currencyEUR' },
  { value: 'currency:USD', key: 'currencyUSD' },
  { value: 'date', key: 'date' },
  { value: 'datetime', key: 'datetime' },
  { value: 'time', key: 'time' },
] as const

interface ColumnsProps {
  columns: ColumnMeta[]
  onChange: (columns: ColumnMeta[]) => void
  readOnly: boolean
}

export function ColumnsEditor({ columns, onChange, readOnly }: ColumnsProps) {
  const { t } = useTranslation()
  if (columns.length === 0) {
    return (
      <Text size="sm" c="dimmed">
        {t('queries.columns.empty')}
      </Text>
    )
  }
  const update = (index: number, change: Partial<ColumnMeta>) =>
    onChange(columns.map((c, i) => (i === index ? { ...c, ...change } : c)))
  const formats = [
    { value: '', label: t('queries.columns.formats.auto') },
    ...FORMATS.map((f) => ({ value: f.value, label: t(`queries.columns.formats.${f.key}`) })),
  ]
  return (
    <Table>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>{t('queries.columns.name')}</Table.Th>
          <Table.Th>{t('queries.columns.type')}</Table.Th>
          <Table.Th>{t('queries.columns.label')}</Table.Th>
          <Table.Th>{t('queries.columns.format')}</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {columns.map((column, index) => (
          <Table.Tr key={`${column.name}-${index}`}>
            <Table.Td>
              <Text size="sm" ff="monospace">
                {column.name}
              </Text>
            </Table.Td>
            <Table.Td>
              <Text size="xs" c="dimmed">
                {column.source_type ?? column.type ?? ''}
              </Text>
            </Table.Td>
            <Table.Td>
              <TextInput
                aria-label={`${t('queries.columns.label')}: ${column.name}`}
                size="xs"
                value={column.label ?? ''}
                onChange={(e) => update(index, { label: e.currentTarget.value || null })}
                readOnly={readOnly}
              />
            </Table.Td>
            <Table.Td>
              <Select
                aria-label={`${t('queries.columns.format')}: ${column.name}`}
                size="xs"
                data={formats}
                value={column.format ?? ''}
                onChange={(v) => update(index, { format: v || null })}
                allowDeselect={false}
                readOnly={readOnly}
              />
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  )
}

// --- Vista previa -------------------------------------------------------------------------------

interface PreviewProps {
  parameters: ParameterDef[]
  values: Values
  onValues: (values: Values) => void
  limit: number
  onLimit: (limit: number) => void
  onRun: () => void
  running: boolean
  result: PreviewResult | undefined
  error: string | null
  canRun: boolean
}

export function PreviewPanel(props: PreviewProps) {
  const { t } = useTranslation()
  const { parameters, values, onValues, result } = props
  return (
    <Stack>
      <Group align="end">
        {parameters
          .filter((p) => p.name)
          .map((p) => (
            <ValueInput
              key={p.name}
              label={p.label || p.name}
              type={p.type ?? 'string'}
              choices={p.choices?.map((c) => fromJson(c.value))}
              value={values[p.name] ?? fromJson(p.default)}
              onChange={(v) => onValues({ ...values, [p.name]: v })}
              required={(p.required ?? true) && p.default == null}
            />
          ))}
        <NumberInput
          label={t('queries.preview.limit')}
          value={props.limit}
          onChange={(v) => props.onLimit(typeof v === 'number' ? v : 100)}
          min={1}
          max={1000}
          w={100}
        />
        <Button
          leftSection={<IconPlayerPlay size={16} />}
          onClick={props.onRun}
          loading={props.running}
          disabled={!props.canRun}
        >
          {t('queries.preview.run')}
        </Button>
      </Group>
      {props.error && (
        <Alert color="red" title={t('queries.preview.title')}>
          {props.error}
        </Alert>
      )}
      {!result && !props.error && (
        <Text size="sm" c="dimmed">
          {t('queries.preview.idle')}
        </Text>
      )}
      {result && <ResultTable result={result} />}
    </Stack>
  )
}

function Cell({ value }: { value: unknown }) {
  const { t } = useTranslation()
  if (value === null || value === undefined)
    return (
      <Text span size="sm" c="dimmed" fs="italic">
        {t('queries.preview.null')}
      </Text>
    )
  return <>{String(value)}</>
}

export function ResultTable({ result }: { result: PreviewResult }) {
  const { t } = useTranslation()
  return (
    <Stack gap="xs">
      <Group gap="xs">
        <Badge variant="light">{t('queries.preview.rows', { count: result.row_count })}</Badge>
        <Badge variant="light" color="gray">
          {t('queries.preview.duration', { ms: result.duration_ms })}
        </Badge>
      </Group>
      {result.truncated && (
        <Alert color="yellow" p="xs">
          {t('queries.preview.truncated', { limit: result.limit })}
        </Alert>
      )}
      {result.row_count === 0 ? (
        <Text size="sm">{t('queries.preview.empty')}</Text>
      ) : (
        <ScrollArea type="auto" mah={420} viewportProps={{ tabIndex: 0 }}>
          <Table striped withTableBorder stickyHeader aria-label={t('queries.preview.title')}>
            <Table.Thead>
              <Table.Tr>
                {result.columns.map((c, i) => (
                  <Table.Th key={i} title={c.source_type}>
                    {c.name}
                  </Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {result.rows.map((row, r) => (
                <Table.Tr key={r}>
                  {row.map((value, c) => (
                    <Table.Td
                      key={c}
                      style={{
                        whiteSpace: 'nowrap',
                        textAlign: ['integer', 'number', 'decimal'].includes(
                          result.columns[c]!.type,
                        )
                          ? 'right'
                          : undefined,
                      }}
                    >
                      <Cell value={value} />
                    </Table.Td>
                  ))}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea>
      )}
    </Stack>
  )
}
