import {
  ActionIcon,
  Alert,
  Button,
  Checkbox,
  FileInput,
  Group,
  Modal,
  Pagination,
  SegmentedControl,
  Stack,
  Table,
  Text,
  TextInput,
} from '@mantine/core'
import { useDebouncedValue, useDisclosure } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import {
  IconCheck,
  IconFileImport,
  IconKey,
  IconPencil,
  IconPlus,
  IconSearch,
  IconTrash,
  IconX,
} from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../../api/errors'
import {
  type ImportMode,
  type RowError,
  type TableColumn,
  type TableDetail,
  useDeleteRow,
  useImportTable,
  useSaveRow,
  useTableRows,
} from '../../api/tables'
import { errorMessage } from '../../app/errorMessage'

const PAGE_SIZE = 50

type Values = Record<string, unknown>

function display(value: unknown) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? '✓' : '✗'
  return String(value)
}

/** Valor para el campo de edición: las fechas y horas, en el formato de los inputs nativos. */
function inputValue(column: TableColumn, value: unknown): string {
  if (value === null || value === undefined) return ''
  if (column.type === 'datetime') return String(value).slice(0, 16)
  return String(value)
}

const INPUT_TYPES: Partial<Record<NonNullable<TableColumn['type']>, string>> = {
  date: 'date',
  datetime: 'datetime-local',
}

/** Rejilla editable de las filas de una tabla interna (quien tiene permiso de edición). */
export function RowsGrid({ table }: { table: TableDetail }) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const [q] = useDebouncedValue(search, 300)
  const [page, setPage] = useState(1)
  const rows = useTableRows(table.id, { q, offset: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE })
  const save = useSaveRow(table.id)
  const remove = useDeleteRow(table.id)
  const [editing, setEditing] = useState<{ id?: number; values: Values } | null>(null)
  const [importing, importModal] = useDisclosure()
  const totalPages = Math.max(1, Math.ceil((rows.data?.total ?? 0) / PAGE_SIZE))

  const start = (id: number | undefined, values: Values) => {
    save.reset()
    setEditing({ id, values: { ...values } })
  }
  const submit = () => {
    if (!editing) return
    const values = Object.fromEntries(
      table.columns.map((c) => [c.name, editing.values[c.name] ?? null]),
    )
    save.mutate(
      { id: editing.id, values },
      {
        onSuccess: () => {
          setEditing(null)
          notifications.show({ color: 'green', message: t('tables.grid.saved') })
        },
      },
    )
  }

  const editor = (n: string) => (
    <Table.Tr key="editor">
      {table.columns.map((column) => (
        <Table.Td key={column.name}>
          {column.type === 'boolean' ? (
            <Checkbox
              aria-label={t('tables.grid.cell', { column: column.label || column.name, n })}
              checked={editing?.values[column.name] === true}
              onChange={(e) => {
                const checked = e.currentTarget.checked
                setEditing(
                  (prev) => prev && { ...prev, values: { ...prev.values, [column.name]: checked } },
                )
              }}
            />
          ) : (
            <TextInput
              size="xs"
              type={INPUT_TYPES[column.type ?? 'string'] ?? 'text'}
              inputMode={
                column.type === 'integer' || column.type === 'number' ? 'decimal' : undefined
              }
              aria-label={t('tables.grid.cell', { column: column.label || column.name, n })}
              value={inputValue(column, editing?.values[column.name])}
              onChange={(e) => {
                const value = e.currentTarget.value
                setEditing(
                  (prev) => prev && { ...prev, values: { ...prev.values, [column.name]: value } },
                )
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') submit()
                if (e.key === 'Escape') setEditing(null)
              }}
            />
          )}
        </Table.Td>
      ))}
      <Table.Td>
        <Group gap={4} wrap="nowrap">
          <ActionIcon
            variant="filled"
            aria-label={t('tables.grid.save')}
            onClick={submit}
            loading={save.isPending}
          >
            <IconCheck size={16} />
          </ActionIcon>
          <ActionIcon
            variant="subtle"
            color="gray"
            aria-label={t('tables.grid.cancel')}
            onClick={() => setEditing(null)}
          >
            <IconX size={16} />
          </ActionIcon>
        </Group>
      </Table.Td>
    </Table.Tr>
  )

  return (
    <Stack>
      <Group justify="space-between">
        <TextInput
          leftSection={<IconSearch size={16} />}
          placeholder={t('tables.grid.search')}
          aria-label={t('tables.grid.search')}
          value={search}
          onChange={(e) => {
            setSearch(e.currentTarget.value)
            setPage(1)
          }}
          w={280}
        />
        <Group gap="xs">
          <Text size="sm" c="dimmed">
            {t('tables.grid.total', { count: rows.data?.total ?? 0 })}
          </Text>
          <Button
            variant="default"
            leftSection={<IconFileImport size={16} />}
            onClick={importModal.open}
          >
            {t('tables.grid.import')}
          </Button>
          <Button
            leftSection={<IconPlus size={16} />}
            onClick={() => start(undefined, {})}
            disabled={editing !== null && editing.id === undefined}
          >
            {t('tables.grid.add')}
          </Button>
        </Group>
      </Group>
      {save.error && <Alert color="red">{errorMessage(save.error, t)}</Alert>}
      <Table.ScrollContainer minWidth={500}>
        <Table striped withTableBorder aria-label={t('tables.grid.label')}>
          <Table.Thead>
            <Table.Tr>
              {table.columns.map((c) => (
                <Table.Th key={c.name}>
                  <Group gap={4} wrap="nowrap">
                    {table.key_columns.includes(c.name) && <IconKey size={12} aria-hidden />}
                    {c.label || c.name}
                  </Group>
                </Table.Th>
              ))}
              <Table.Th w={90} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {editing !== null && editing.id === undefined && editor(t('tables.grid.newRow'))}
            {rows.data?.items.map((row, i) => {
              const n = String((page - 1) * PAGE_SIZE + i + 1)
              if (editing?.id === row.id) return editor(n)
              return (
                <Table.Tr key={row.id}>
                  {table.columns.map((c) => (
                    <Table.Td key={c.name}>{display(row.values[c.name])}</Table.Td>
                  ))}
                  <Table.Td>
                    <Group gap={4} wrap="nowrap">
                      <ActionIcon
                        variant="subtle"
                        aria-label={t('tables.grid.edit', { n })}
                        onClick={() => start(row.id, row.values)}
                      >
                        <IconPencil size={16} />
                      </ActionIcon>
                      <ActionIcon
                        variant="subtle"
                        color="red"
                        aria-label={t('tables.grid.remove', { n })}
                        loading={remove.isPending && remove.variables === row.id}
                        onClick={() =>
                          remove.mutate(row.id, {
                            onSuccess: () =>
                              notifications.show({ message: t('tables.grid.removed') }),
                          })
                        }
                      >
                        <IconTrash size={16} />
                      </ActionIcon>
                    </Group>
                  </Table.Td>
                </Table.Tr>
              )
            })}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {rows.data?.items.length === 0 && editing === null && (
        <Text c="dimmed" ta="center">
          {t('tables.grid.empty')}
        </Text>
      )}
      {totalPages > 1 && <Pagination value={page} onChange={setPage} total={totalPages} />}
      <ImportModal tableId={table.id} opened={importing} onClose={importModal.close} />
    </Stack>
  )
}

function ImportModal({
  tableId,
  opened,
  onClose,
}: {
  tableId: number
  opened: boolean
  onClose: () => void
}) {
  const { t } = useTranslation()
  const run = useImportTable(tableId)
  const [file, setFile] = useState<File | null>(null)
  const [mode, setMode] = useState<ImportMode>('upsert')
  const errors =
    run.error instanceof ApiError
      ? ((run.error.detail as { errors?: RowError[] } | undefined)?.errors ?? [])
      : []

  const close = () => {
    run.reset()
    setFile(null)
    onClose()
  }

  return (
    <Modal opened={opened} onClose={close} title={t('tables.import.title')} size="lg">
      <Stack>
        <Text size="sm" c="dimmed">
          {t('tables.import.help')}
        </Text>
        <FileInput
          label={t('tables.import.file')}
          accept=".csv,.txt,.tsv,.xlsx,.xlsm,.json"
          value={file}
          onChange={(f) => {
            run.reset()
            setFile(f)
          }}
          clearable
        />
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            {t('tables.import.mode')}
          </Text>
          <SegmentedControl
            data={(['upsert', 'append', 'replace'] as const).map((m) => ({
              value: m,
              label: t(`tables.import.modes.${m}`),
            }))}
            value={mode}
            onChange={(v) => setMode(v as ImportMode)}
          />
        </Stack>
        {run.error != null && (
          <Alert color="red">
            {errorMessage(run.error, t)}
            {errors.length > 0 && (
              <Table mt="xs" aria-label={t('tables.import.errors')}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>{t('tables.import.line')}</Table.Th>
                    <Table.Th>{t('tables.import.problem')}</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {errors.map((e) => (
                    <Table.Tr key={e.row}>
                      <Table.Td>{e.row}</Table.Td>
                      <Table.Td>{e.message}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            )}
          </Alert>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={close}>
            {t('common.cancel')}
          </Button>
          <Button
            leftSection={<IconFileImport size={16} />}
            disabled={file === null}
            loading={run.isPending}
            onClick={() =>
              file &&
              run.mutate(
                { file, mode },
                {
                  onSuccess: (result) => {
                    notifications.show({ color: 'green', message: t('tables.import.done', result) })
                    close()
                  },
                },
              )
            }
          >
            {t('tables.import.submit')}
          </Button>
        </Group>
      </Stack>
    </Modal>
  )
}
