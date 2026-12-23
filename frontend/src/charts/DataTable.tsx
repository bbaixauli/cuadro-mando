import { Table, UnstyledButton } from '@mantine/core'
import { IconArrowDown, IconArrowUp, IconArrowsSort } from '@tabler/icons-react'
import {
  createColumnHelper,
  createSortedRowModel,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  tableFeatures,
  useTable,
} from '@tanstack/react-table'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { formatValue, isNumericType, toNumber } from './format'
import { columnLabel, type ChartResult } from './shape'

type Row = unknown[]

const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
})
const helper = createColumnHelper<typeof features, Row>()

/** Tabla de datos con orden por columna (clic o teclado en la cabecera) y valores formateados. */
export function DataTable({ result, label }: { result: ChartResult; label: string }) {
  const { t } = useTranslation()
  const columns = useMemo(
    () =>
      helper.columns(
        result.columns.map((column, i) =>
          helper.accessor((row: Row) => (isNumericType(column.type) ? toNumber(row[i]) : row[i]), {
            id: column.name,
            header: columnLabel(column),
            sortFn: isNumericType(column.type) ? 'basic' : 'alphanumeric',
            sortUndefined: 'last',
            cell: (info) => formatValue(info.getValue(), column.format, column.type),
          }),
        ),
      ),
    [result.columns],
  )
  const table = useTable({ features, columns, data: result.rows })

  return (
    <Table
      striped
      stickyHeader
      fz="xs"
      aria-label={label}
      style={{ fontVariantNumeric: 'tabular-nums' }}
    >
      <Table.Thead>
        {table.getHeaderGroups().map((group) => (
          <Table.Tr key={group.id}>
            {group.headers.map((header, i) => {
              const sorted = header.column.getIsSorted()
              const numeric = isNumericType(result.columns[i]?.type)
              const Icon =
                sorted === 'asc' ? IconArrowUp : sorted === 'desc' ? IconArrowDown : IconArrowsSort
              return (
                <Table.Th
                  key={header.id}
                  aria-sort={
                    sorted === 'asc' ? 'ascending' : sorted === 'desc' ? 'descending' : 'none'
                  }
                  style={{ textAlign: numeric ? 'right' : 'left', whiteSpace: 'nowrap' }}
                >
                  <UnstyledButton
                    onClick={header.column.getToggleSortingHandler()}
                    title={t('charts.sortBy', { column: String(header.column.columnDef.header) })}
                    fz="xs"
                    fw={600}
                  >
                    <table.FlexRender header={header} />{' '}
                    <Icon size={12} aria-hidden style={{ opacity: sorted ? 1 : 0.4 }} />
                  </UnstyledButton>
                </Table.Th>
              )
            })}
          </Table.Tr>
        ))}
      </Table.Thead>
      <Table.Tbody>
        {table.getRowModel().rows.map((row) => (
          <Table.Tr key={row.id}>
            {row.getAllCells().map((cell, i) => (
              <Table.Td
                key={cell.id}
                style={{ textAlign: isNumericType(result.columns[i]?.type) ? 'right' : 'left' }}
              >
                <table.FlexRender cell={cell} />
              </Table.Td>
            ))}
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  )
}
