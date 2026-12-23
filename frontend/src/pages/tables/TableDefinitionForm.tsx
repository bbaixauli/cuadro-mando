import {
  ActionIcon,
  Alert,
  Button,
  Checkbox,
  Group,
  List,
  Select,
  Stack,
  Table,
  Text,
  Textarea,
  TextInput,
} from '@mantine/core'
import { IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../../api/errors'
import {
  COLUMN_TYPES,
  type RowError,
  type TableColumn,
  type TableDetail,
  type TableIn,
} from '../../api/tables'
import { errorMessage } from '../../app/errorMessage'

interface ColumnState extends TableColumn {
  key: boolean
}

const EMPTY: ColumnState = { name: '', type: 'string', label: null, required: false, key: false }

interface Props {
  initial?: TableDetail
  submitLabel: string
  pending: boolean
  error: unknown
  onSubmit: (body: TableIn) => void
}

/** Nombre, descripción y columnas (tipo, etiqueta, obligatoria y clave) de una tabla interna. */
export function TableDefinitionForm({ initial, submitLabel, pending, error, onSubmit }: Props) {
  const { t } = useTranslation()
  const [name, setName] = useState(initial?.name ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const [columns, setColumns] = useState<ColumnState[]>(
    initial
      ? initial.columns.map((c) => ({ ...c, key: initial.key_columns.includes(c.name) }))
      : [{ ...EMPTY, name: 'codigo', key: true }],
  )
  const keyColumns = columns.filter((c) => c.key).map((c) => c.name)
  const update = (index: number, patch: Partial<ColumnState>) =>
    setColumns(columns.map((c, i) => (i === index ? { ...c, ...patch } : c)))
  const rowErrors =
    error instanceof ApiError
      ? ((error.detail as { errors?: RowError[] } | undefined)?.errors ?? [])
      : []

  const submit = () =>
    onSubmit({
      name: name.trim(),
      description: description.trim() || null,
      columns: columns.map(({ key: _key, ...c }) => ({
        ...c,
        name: c.name.trim(),
        label: c.label?.trim() || null,
      })),
      key_columns: keyColumns,
    })

  return (
    <Stack>
      <TextInput
        label={t('tables.name')}
        value={name}
        onChange={(e) => setName(e.currentTarget.value)}
        required
        maxLength={200}
      />
      <Textarea
        label={t('tables.description')}
        value={description}
        onChange={(e) => setDescription(e.currentTarget.value)}
        autosize
        maxLength={1000}
      />
      <Text fw={500} size="sm">
        {t('tables.definition.columns')}
      </Text>
      <Text size="xs" c="dimmed">
        {t('tables.definition.help')}
      </Text>
      <Table.ScrollContainer minWidth={600}>
        <Table aria-label={t('tables.definition.columns')}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('tables.definition.headers.name')}</Table.Th>
              <Table.Th>{t('tables.definition.headers.label')}</Table.Th>
              <Table.Th>{t('tables.definition.headers.type')}</Table.Th>
              <Table.Th>{t('tables.definition.headers.required')}</Table.Th>
              <Table.Th>{t('tables.definition.headers.key')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {columns.map((column, i) => (
              <Table.Tr key={i}>
                <Table.Td>
                  <TextInput
                    aria-label={t('tables.definition.columnName', { n: i + 1 })}
                    value={column.name}
                    onChange={(e) => update(i, { name: e.currentTarget.value })}
                    placeholder="codigo"
                  />
                </Table.Td>
                <Table.Td>
                  <TextInput
                    aria-label={t('tables.definition.columnLabel', { n: i + 1 })}
                    value={column.label ?? ''}
                    onChange={(e) => update(i, { label: e.currentTarget.value })}
                  />
                </Table.Td>
                <Table.Td>
                  <Select
                    aria-label={t('tables.definition.columnType', { n: i + 1 })}
                    data={COLUMN_TYPES.map((type) => ({
                      value: type,
                      label: t(`tables.types.${type}`),
                    }))}
                    value={column.type ?? 'string'}
                    onChange={(v) => v && update(i, { type: v as TableColumn['type'] })}
                    allowDeselect={false}
                    w={140}
                  />
                </Table.Td>
                <Table.Td>
                  <Checkbox
                    aria-label={t('tables.definition.columnRequired', { n: i + 1 })}
                    checked={column.required || column.key}
                    disabled={column.key}
                    onChange={(e) => update(i, { required: e.currentTarget.checked })}
                  />
                </Table.Td>
                <Table.Td>
                  <Checkbox
                    aria-label={t('tables.definition.columnKey', { n: i + 1 })}
                    checked={column.key}
                    onChange={(e) => update(i, { key: e.currentTarget.checked })}
                  />
                </Table.Td>
                <Table.Td>
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    aria-label={t('tables.definition.removeColumn', { n: i + 1 })}
                    onClick={() => setColumns(columns.filter((_, j) => j !== i))}
                    disabled={columns.length === 1}
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Group justify="space-between">
        <Button
          variant="subtle"
          leftSection={<IconPlus size={16} />}
          onClick={() => setColumns([...columns, { ...EMPTY }])}
        >
          {t('tables.definition.addColumn')}
        </Button>
        <Button
          onClick={submit}
          loading={pending}
          disabled={!name.trim() || keyColumns.length === 0 || columns.some((c) => !c.name.trim())}
        >
          {submitLabel}
        </Button>
      </Group>
      {keyColumns.length === 0 && <Alert color="yellow">{t('tables.definition.noKey')}</Alert>}
      {error != null && (
        <Alert color="red">
          {errorMessage(error, t)}
          {rowErrors.length > 0 && (
            <>
              <Text size="sm" mt="xs">
                {t('tables.definition.rowErrors')}
              </Text>
              <List size="sm">
                {rowErrors.map((e) => (
                  <List.Item key={e.row}>
                    {e.row}: {e.message}
                  </List.Item>
                ))}
              </List>
            </>
          )}
        </Alert>
      )}
    </Stack>
  )
}
