import {
  Alert,
  Button,
  Checkbox,
  Code,
  Group,
  Modal,
  MultiSelect,
  ScrollArea,
  Select,
  Stack,
  Text,
  Textarea,
} from '@mantine/core'
import { IconAlertTriangle, IconSparkles } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useAssistSql } from '../../api/assistant'
import { useSchemaExplorer } from '../../api/explorer'
import { useLlmStatus } from '../../api/llm'
import { errorMessage } from '../../app/errorMessage'

const MAX_TABLES = 30
const SEP = '\u0000' // separador de esquema y tabla en los valores del selector

interface Props {
  connectionId: number
  currentSql: string
  parameters: string[]
  opened: boolean
  onClose: () => void
  /** Sustituye el SQL del editor por la propuesta aceptada. */
  onAccept: (sql: string) => void
}

/** Asistente de consultas: petición en lenguaje natural → SQL propuesto para revisar. */
export function SqlAssistant({
  connectionId,
  currentSql,
  parameters,
  opened,
  onClose,
  onAccept,
}: Props) {
  const { t } = useTranslation()
  const [schema, setSchema] = useState<string | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [prompt, setPrompt] = useState('')
  const [modify, setModify] = useState(currentSql.trim() !== '')
  const assist = useAssistSql()
  const llm = useLlmStatus()
  const { schemas, tables } = useSchemaExplorer(connectionId, schema)

  // Esquema por defecto de la conexión, en cuanto se conoce.
  const fallback = schemas.data?.default_schema ?? schemas.data?.schemas[0] ?? null
  if (schema === null && fallback !== null) setSchema(fallback)

  const label = (value: string) => value.split(SEP).join('.')
  const options = [
    ...(tables.data?.tables ?? []).map((table) => ({
      value: `${schema}${SEP}${table.name}`,
      label: table.comment ? `${table.name} — ${table.comment}` : table.name,
    })),
    // Las elegidas en otros esquemas siguen a la vista.
    ...picked
      .filter((value) => !value.startsWith(`${schema}${SEP}`))
      .map((value) => ({ value, label: label(value) })),
  ]

  const generate = () =>
    assist.mutate({
      connection_id: connectionId,
      prompt,
      tables: picked.map((value) => {
        const [schemaName = '', name = ''] = value.split(SEP)
        return { schema_name: schemaName, name }
      }),
      current_sql: modify ? currentSql : null,
      parameters,
    })

  const close = () => {
    assist.reset()
    onClose()
  }
  const result = assist.data
  const examples = llm.data?.data.example_values ?? 0
  const warnings = result
    ? [
        ...result.errors.map((e) => e.message),
        ...(result.unknown_tables.length
          ? [t('queries.assistant.unknownTables', { names: result.unknown_tables.join(', ') })]
          : []),
        ...(result.context_truncated ? [t('queries.assistant.contextTruncated')] : []),
        ...(result.truncated ? [t('queries.assistant.replyTruncated')] : []),
      ]
    : []

  return (
    <Modal opened={opened} onClose={close} title={t('queries.assistant.title')} size="xl">
      <Stack>
        <Text size="sm" c="dimmed">
          {t('queries.assistant.intro')}{' '}
          {examples > 0
            ? t('queries.assistant.dataLocal', { count: examples })
            : t('queries.assistant.dataStrict')}
        </Text>
        <Group grow align="start">
          <Select
            label={t('queries.assistant.schema')}
            data={schemas.data?.schemas ?? []}
            value={schema}
            onChange={setSchema}
            searchable
            allowDeselect={false}
          />
          <MultiSelect
            label={t('queries.assistant.tables')}
            description={t('queries.assistant.tablesHelp', { max: MAX_TABLES })}
            data={options}
            value={picked}
            onChange={setPicked}
            searchable
            maxValues={MAX_TABLES}
            nothingFoundMessage={t('queries.assistant.noTables')}
          />
        </Group>
        <Textarea
          label={t('queries.assistant.prompt')}
          placeholder={t('queries.assistant.promptPlaceholder')}
          value={prompt}
          onChange={(e) => setPrompt(e.currentTarget.value)}
          autosize
          minRows={3}
          maxLength={4000}
        />
        {currentSql.trim() !== '' && (
          <Checkbox
            label={t('queries.assistant.modify')}
            checked={modify}
            onChange={(e) => setModify(e.currentTarget.checked)}
          />
        )}
        <Group justify="flex-end">
          <Button
            leftSection={<IconSparkles size={16} />}
            onClick={generate}
            loading={assist.isPending}
            disabled={picked.length === 0 || prompt.trim().length < 3}
          >
            {t('queries.assistant.generate')}
          </Button>
        </Group>

        {assist.error && <Alert color="red">{errorMessage(assist.error, t)}</Alert>}
        {result && (
          <Stack gap="xs">
            {warnings.length > 0 && (
              <Alert
                color={result.valid ? 'yellow' : 'red'}
                icon={<IconAlertTriangle size={18} />}
                title={
                  result.valid ? t('queries.assistant.review') : t('queries.assistant.invalid')
                }
              >
                <Stack gap={2}>
                  {warnings.map((w) => (
                    <Text key={w} size="sm">
                      {w}
                    </Text>
                  ))}
                </Stack>
              </Alert>
            )}
            <Text size="sm" fw={500}>
              {t('queries.assistant.proposal')}
            </Text>
            <ScrollArea.Autosize mah={260}>
              <Code block aria-label={t('queries.assistant.proposal')}>
                {result.sql}
              </Code>
            </ScrollArea.Autosize>
            {result.explanation && (
              <>
                <Text size="sm" fw={500}>
                  {t('queries.assistant.explanation')}
                </Text>
                <Text size="sm">{result.explanation}</Text>
              </>
            )}
            <Text size="xs" c="dimmed">
              {t('queries.assistant.notExecuted', { model: result.model })}
              {result.example_tables > 0 &&
                ` ${t('queries.assistant.examples', { count: result.example_tables })}`}
            </Text>
            <Group justify="flex-end">
              <Button variant="default" onClick={close}>
                {t('common.cancel')}
              </Button>
              <Button
                onClick={() => {
                  onAccept(result.sql)
                  close()
                }}
              >
                {t('queries.assistant.accept')}
              </Button>
            </Group>
          </Stack>
        )}
      </Stack>
    </Modal>
  )
}
