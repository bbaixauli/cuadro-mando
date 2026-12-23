import { Table } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { formatValue } from './format'
import { columnLabel, type Pivot } from './shape'

/** Tabla dinámica: cabeceras de fila y de columna como celdas de cabecera, con totales. */
export function PivotTable({ data, label }: { data: Pivot; label: string }) {
  const { t } = useTranslation()
  const measures = data.measureColumns
  const many = measures.length > 1
  const value = (v: number | null, m: number) =>
    formatValue(v, measures[m]?.format, measures[m]?.type)
  const numeric = { textAlign: 'right' as const }
  const total = { fontWeight: 600 }

  return (
    <Table
      striped
      withColumnBorders
      stickyHeader
      fz="xs"
      aria-label={label}
      style={{ fontVariantNumeric: 'tabular-nums' }}
    >
      <Table.Thead>
        <Table.Tr>
          {data.rowColumns.map((c) => (
            <Table.Th key={c.name} rowSpan={many ? 2 : 1} scope="col">
              {columnLabel(c)}
            </Table.Th>
          ))}
          {data.columnKeys.map((key) => (
            <Table.Th
              key={key}
              colSpan={measures.length}
              scope="colgroup"
              style={{ ...numeric, whiteSpace: 'nowrap' }}
            >
              {key}
            </Table.Th>
          ))}
          {data.rowTotals && (
            <Table.Th colSpan={measures.length} scope="colgroup" style={numeric}>
              {t('charts.total')}
            </Table.Th>
          )}
        </Table.Tr>
        {many && (
          <Table.Tr>
            {[...data.columnKeys, ...(data.rowTotals ? [t('charts.total')] : [])].map((key) =>
              measures.map((m) => (
                <Table.Th key={`${key}-${m.name}`} scope="col" style={numeric}>
                  {columnLabel(m)}
                </Table.Th>
              )),
            )}
          </Table.Tr>
        )}
      </Table.Thead>
      <Table.Tbody>
        {data.rows.map((row, r) => (
          <Table.Tr key={row.keys.join('\u0000')}>
            {row.keys.map((key, k) => (
              <Table.Th key={k} scope="row" fw={400}>
                {key}
              </Table.Th>
            ))}
            {row.cells.map((cell, c) =>
              cell.map((v, m) => (
                <Table.Td key={`${c}-${m}`} style={numeric}>
                  {value(v, m)}
                </Table.Td>
              )),
            )}
            {data.rowTotals?.[r]?.map((v, m) => (
              <Table.Td key={`t-${m}`} style={{ ...numeric, ...total }}>
                {value(v, m)}
              </Table.Td>
            ))}
          </Table.Tr>
        ))}
        {data.columnTotals && (
          <Table.Tr>
            <Table.Th scope="row" colSpan={data.rowColumns.length}>
              {t('charts.total')}
            </Table.Th>
            {data.columnTotals.map((cell, c) =>
              cell.map((v, m) => (
                <Table.Td key={`${c}-${m}`} style={{ ...numeric, ...total }}>
                  {value(v, m)}
                </Table.Td>
              )),
            )}
            {data.grandTotals?.map((v, m) => (
              <Table.Td key={`g-${m}`} style={{ ...numeric, ...total }}>
                {value(v, m)}
              </Table.Td>
            ))}
          </Table.Tr>
        )}
      </Table.Tbody>
    </Table>
  )
}
