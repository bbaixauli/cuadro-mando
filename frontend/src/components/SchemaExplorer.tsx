import {
  ActionIcon,
  Alert,
  Badge,
  Group,
  Loader,
  NavLink,
  ScrollArea,
  Select,
  Stack,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { IconColumns, IconEye, IconRefresh, IconSearch, IconTable } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { type TableInfo, useSchemaExplorer } from '../api/explorer'
import { errorMessage } from '../app/errorMessage'

interface Props {
  connectionId: number
  /** Al pulsar una tabla o columna (p. ej. insertar su nombre en el editor SQL). */
  onPick?: (text: string) => void
  height?: number | string
}

/** Panel con los esquemas, tablas, vistas y columnas de una conexión. */
export function SchemaExplorer({ connectionId, onPick, height = 500 }: Props) {
  const { t } = useTranslation()
  const [chosen, setChosen] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [schemaFromList, setSchemaFromList] = useState<string | null>(null)
  // Esquema elegido o, mientras no se elija, el por defecto de la conexión (o el primero).
  const explorer = useSchemaExplorer(connectionId, chosen ?? schemaFromList)
  const { schemas, tables } = explorer
  const fallback = schemas.data
    ? ((schemas.data.default_schema && schemas.data.schemas.includes(schemas.data.default_schema)
        ? schemas.data.default_schema
        : schemas.data.schemas[0]) ?? null)
    : null
  if (fallback !== schemaFromList && chosen === null) setSchemaFromList(fallback)
  const schema = chosen ?? schemaFromList

  const needle = search.trim().toLowerCase()
  const visible = (tables.data?.tables ?? []).filter(
    (table) =>
      !needle ||
      table.name.toLowerCase().includes(needle) ||
      table.columns.some((c) => c.name.toLowerCase().includes(needle)),
  )
  const error = schemas.error ?? tables.error

  return (
    <Stack gap="xs" h={height}>
      <Group gap="xs" wrap="nowrap">
        <Select
          aria-label={t('explorer.schema')}
          placeholder={t('explorer.schema')}
          data={schemas.data?.schemas ?? []}
          value={schema}
          onChange={setChosen}
          searchable
          allowDeselect={false}
          flex={1}
        />
        <Tooltip label={t('explorer.refresh')}>
          <ActionIcon
            variant="default"
            size="lg"
            aria-label={t('explorer.refresh')}
            loading={explorer.refreshing}
            onClick={() => void explorer.refresh()}
          >
            <IconRefresh size={16} />
          </ActionIcon>
        </Tooltip>
      </Group>
      <TextInput
        aria-label={t('explorer.search')}
        placeholder={t('explorer.search')}
        leftSection={<IconSearch size={14} />}
        value={search}
        onChange={(e) => setSearch(e.currentTarget.value)}
        size="xs"
      />
      {error && (
        <Alert color="red" role="alert">
          {errorMessage(error, t)}
        </Alert>
      )}
      {(schemas.isLoading || tables.isLoading) && (
        <Loader size="sm" aria-label={t('explorer.loading')} />
      )}
      {tables.data?.truncated && (
        <Text size="xs" c="orange">
          {t('explorer.truncated')}
        </Text>
      )}
      <ScrollArea flex={1} type="auto">
        {tables.data && visible.length === 0 && (
          <Text size="sm" c="dimmed">
            {t('explorer.empty')}
          </Text>
        )}
        {visible.map((table) => (
          <TableNode
            key={table.name}
            table={table}
            onPick={onPick}
            opened={needle.length > 0 && !table.name.toLowerCase().includes(needle)}
          />
        ))}
      </ScrollArea>
      {tables.data && (
        <Text size="xs" c="dimmed">
          {t('explorer.cachedAt', {
            date: new Date(tables.data.cached_at).toLocaleString('es-ES'),
          })}
        </Text>
      )}
    </Stack>
  )
}

function TableNode({
  table,
  onPick,
  opened,
}: {
  table: TableInfo
  onPick?: (text: string) => void
  opened: boolean
}) {
  const { t } = useTranslation()
  return (
    // Botones, no enlaces sin destino: así se alcanzan con el teclado y admiten aria-expanded.
    <NavLink
      component="button"
      label={table.name}
      description={table.comment ?? undefined}
      leftSection={table.kind === 'view' ? <IconEye size={14} /> : <IconTable size={14} />}
      rightSection={
        table.kind === 'view' ? (
          <Badge size="xs" variant="light">
            {t('explorer.view')}
          </Badge>
        ) : undefined
      }
      defaultOpened={opened}
      onDoubleClick={() => onPick?.(table.name)}
      childrenOffset={16}
    >
      {table.columns.map((column) => (
        <NavLink
          component="button"
          key={column.name}
          label={column.name}
          description={`${column.type}${column.nullable ? '' : ' · NOT NULL'}`}
          leftSection={<IconColumns size={12} />}
          onClick={() => onPick?.(column.name)}
          py={2}
        />
      ))}
    </NavLink>
  )
}
