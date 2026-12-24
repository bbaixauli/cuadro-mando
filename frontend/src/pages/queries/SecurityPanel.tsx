import {
  ActionIcon,
  Alert,
  Autocomplete,
  Button,
  Card,
  Group,
  Loader,
  MultiSelect,
  NumberInput,
  Radio,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Table,
  TagsInput,
  Text,
  Title,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconDeviceFloppy, IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLlmStatus } from '../../api/llm'
import type { QueryDetail } from '../../api/savedQueries'
import {
  type AggRuleIn,
  type RowRuleIn,
  type Security,
  useSaveSecurity,
  useSaveLlmAccess,
  useSecurity,
} from '../../api/security'
import { type ObjectType, useSharing } from '../../api/sharing'
import { errorMessage } from '../../app/errorMessage'

const ALL = 'all'

/** Seguridad de fila del dataset de una consulta (solo quien la edita). */
export function SecurityPanel({ query }: { query: QueryDetail }) {
  const { t } = useTranslation()
  const datasetId = query.dataset_id
  if (datasetId === null) return <Text c="dimmed">{t('security.noDataset')}</Text>
  return <DatasetSecurityPanel datasetId={datasetId} objectType="query" objectId={query.id} />
}

/**
 * Seguridad de datos de un dataset. Los roles que se ofrecen son los que tienen acceso al objeto
 * del que sale (consulta o tabla interna).
 */
export function DatasetSecurityPanel({
  datasetId,
  objectType,
  objectId,
}: {
  datasetId: number
  objectType: ObjectType
  objectId: number
}) {
  const { t } = useTranslation()
  const security = useSecurity(datasetId)
  const sharing = useSharing(objectType, objectId)
  if (security.isPending || sharing.isPending) {
    return <Loader size="sm" aria-label={t('schedule.loading')} />
  }
  if (security.error) return <Alert color="red">{errorMessage(security.error, t)}</Alert>
  const roles = (sharing.data?.roles ?? []).map((r) => ({ value: String(r.id), label: r.name }))
  return (
    <Stack>
      <SecurityForm
        key={JSON.stringify({ ...security.data, llm: null })}
        datasetId={datasetId}
        initial={security.data}
        roles={roles}
      />
      {/* Sin clave que dependa de sus datos: al guardar no se vuelve a montar (y avisa). */}
      <LlmAccessCard datasetId={datasetId} initial={security.data} />
    </Stack>
  )
}

/** Envío al LLM: si se puede analizar el dataset y qué columnas nunca se envían. */
type LlmChoice = 'default' | 'allow' | 'deny'

const toChoice = (allowed: boolean | null | undefined): LlmChoice =>
  allowed == null ? 'default' : allowed ? 'allow' : 'deny'

function LlmAccessCard({ datasetId, initial }: { datasetId: number; initial: Security }) {
  const { t } = useTranslation()
  const llm = useLlmStatus()
  const save = useSaveLlmAccess(datasetId)
  const [choice, setChoice] = useState<LlmChoice>(toChoice(initial.llm.allowed))
  const [masked, setMasked] = useState(initial.llm.masked_columns)
  if (!llm.data?.enabled) return null
  const local = initial.llm.policy === 'local'
  const effective = choice === 'default' ? initial.llm.default : choice === 'allow'
  const columns = initial.columns.map((c) => ({ value: c.name, label: c.label || c.name }))
  return (
    <Card withBorder>
      <Stack>
        <Title order={3} size="h4">
          {t('security.llm.title')}
        </Title>
        <Text size="sm" c="dimmed">
          {t('security.llm.intro', { rows: llm.data.data.sample_rows })}
        </Text>
        <Alert color={local ? 'blue' : 'gray'} variant="light">
          {t(local ? 'security.llm.policyLocal' : 'security.llm.policyStrict')}
        </Alert>
        <Radio.Group
          label={t('security.llm.choice')}
          value={choice}
          onChange={(value) => setChoice(value as LlmChoice)}
        >
          <Group mt="xs">
            <Radio
              value="default"
              label={t('security.llm.byDefault', {
                value: t(
                  initial.llm.default ? 'security.llm.allowedShort' : 'security.llm.deniedShort',
                ),
              })}
            />
            <Radio value="allow" label={t('security.llm.allow')} />
            <Radio value="deny" label={t('security.llm.deny')} />
          </Group>
        </Radio.Group>
        <MultiSelect
          label={t('security.llm.masked')}
          description={t('security.llm.maskedHelp')}
          data={columns}
          value={masked}
          onChange={setMasked}
          searchable
          disabled={!effective}
        />
        <Group justify="flex-end">
          <Button
            onClick={() =>
              save.mutate(
                {
                  allowed: choice === 'default' ? null : choice === 'allow',
                  masked_columns: masked,
                },
                {
                  onSuccess: () =>
                    notifications.show({ color: 'green', message: t('security.llm.saved') }),
                },
              )
            }
            loading={save.isPending}
          >
            {t('security.llm.save')}
          </Button>
        </Group>
        {save.error && <Alert color="red">{errorMessage(save.error, t)}</Alert>}
      </Stack>
    </Card>
  )
}

interface FormProps {
  datasetId: number
  initial: Security
  roles: { value: string; label: string }[]
}

function SecurityForm({ datasetId, initial, roles }: FormProps) {
  const { t } = useTranslation()
  const save = useSaveSecurity(datasetId)
  const [enabled, setEnabled] = useState(initial.row_security)
  const [exempt, setExempt] = useState(initial.exempt_role_ids.map(String))
  const [rules, setRules] = useState<RowRuleIn[]>(initial.rules.map(({ id: _id, ...rule }) => rule))
  const [aggRules, setAggRules] = useState<AggRuleIn[]>(
    initial.aggregation_rules.map(({ id: _id, ...rule }) => rule),
  )
  const columns = initial.columns.map((c) => ({ value: c.name, label: c.label || c.name }))
  const roleOptions = [{ value: ALL, label: t('security.allUsers') }, ...roles]

  const update = (index: number, patch: Partial<RowRuleIn>) =>
    setRules(rules.map((r, i) => (i === index ? { ...r, ...patch } : r)))

  const submit = () =>
    save.mutate(
      {
        row_security: enabled,
        exempt_role_ids: exempt.map(Number),
        rules,
        aggregation_rules: aggRules,
      },
      { onSuccess: () => notifications.show({ color: 'green', message: t('security.saved') }) },
    )

  return (
    <Card withBorder>
      <Stack>
        <Title order={2} size="h3">
          {t('security.title')}
        </Title>
        <Text size="sm" c="dimmed">
          {t('security.help')}
        </Text>
        <Switch
          label={t('security.enabled')}
          checked={enabled}
          onChange={(e) => setEnabled(e.currentTarget.checked)}
        />
        {enabled && rules.length === 0 && <Alert color="yellow">{t('security.denyAll')}</Alert>}
        <MultiSelect
          label={t('security.exempt')}
          description={t('security.exemptHelp')}
          data={roles}
          value={exempt}
          onChange={setExempt}
          searchable
          clearable
        />
        <Table aria-label={t('security.rules')}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('security.columns.role')}</Table.Th>
              <Table.Th>{t('security.columns.column')}</Table.Th>
              <Table.Th>{t('security.columns.source')}</Table.Th>
              <Table.Th>{t('security.columns.values')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rules.map((rule, i) => (
              <Table.Tr key={i}>
                <Table.Td>
                  <Select
                    aria-label={t('security.ruleRole', { n: i + 1 })}
                    data={roleOptions}
                    value={rule.role_id == null ? ALL : String(rule.role_id)}
                    onChange={(v) => update(i, { role_id: !v || v === ALL ? null : Number(v) })}
                    allowDeselect={false}
                  />
                </Table.Td>
                <Table.Td>
                  <Select
                    aria-label={t('security.ruleColumn', { n: i + 1 })}
                    data={columns}
                    value={rule.column || null}
                    onChange={(v) => update(i, { column: v ?? '' })}
                    searchable
                  />
                </Table.Td>
                <Table.Td>
                  <SegmentedControl
                    size="xs"
                    data={[
                      { value: 'attribute', label: t('security.sources.attribute') },
                      { value: 'fixed', label: t('security.sources.fixed') },
                      { value: 'table', label: t('security.sources.table') },
                    ]}
                    value={rule.source}
                    onChange={(v) => update(i, sourcePatch(v as RowRuleIn['source'], rule))}
                  />
                </Table.Td>
                <Table.Td>
                  {rule.source === 'table' ? (
                    <TableRuleFields
                      n={i + 1}
                      rule={rule}
                      tables={initial.tables}
                      attributes={initial.attributes}
                      onChange={(patch) => update(i, patch)}
                    />
                  ) : rule.source === 'attribute' ? (
                    <Autocomplete
                      aria-label={t('security.ruleAttribute', { n: i + 1 })}
                      data={initial.attributes}
                      value={rule.attribute ?? ''}
                      onChange={(v) => update(i, { attribute: v })}
                      placeholder="provincia"
                    />
                  ) : (
                    <TagsInput
                      aria-label={t('security.ruleValues', { n: i + 1 })}
                      value={(rule.values ?? []).map(String)}
                      onChange={(v) => update(i, { values: v })}
                      placeholder={t('security.valuesPlaceholder')}
                    />
                  )}
                </Table.Td>
                <Table.Td>
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    aria-label={t('security.removeRule', { n: i + 1 })}
                    onClick={() => setRules(rules.filter((_, j) => j !== i))}
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        <Button
          variant="subtle"
          leftSection={<IconPlus size={16} />}
          onClick={() =>
            setRules([
              ...rules,
              { role_id: null, column: '', source: 'attribute', attribute: 'username' },
            ])
          }
        >
          {t('security.addRule')}
        </Button>

        <Title order={3} size="h4" mt="md">
          {t('security.aggregation.title')}
        </Title>
        <Text size="sm" c="dimmed">
          {t('security.aggregation.help')}
        </Text>
        <Table aria-label={t('security.aggregation.title')}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('security.columns.role')}</Table.Th>
              <Table.Th>{t('security.aggregation.groupBy')}</Table.Th>
              <Table.Th>{t('security.aggregation.minGroupSize')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {aggRules.map((rule, i) => (
              <Table.Tr key={i}>
                <Table.Td>
                  <Select
                    aria-label={t('security.aggregation.role', { n: i + 1 })}
                    data={roleOptions}
                    value={rule.role_id == null ? ALL : String(rule.role_id)}
                    onChange={(v) =>
                      setAggRules(
                        aggRules.map((r, j) =>
                          j === i ? { ...r, role_id: !v || v === ALL ? null : Number(v) } : r,
                        ),
                      )
                    }
                    allowDeselect={false}
                  />
                </Table.Td>
                <Table.Td>
                  <MultiSelect
                    aria-label={t('security.aggregation.columns', { n: i + 1 })}
                    data={columns}
                    value={rule.group_by ?? []}
                    onChange={(v) =>
                      setAggRules(aggRules.map((r, j) => (j === i ? { ...r, group_by: v } : r)))
                    }
                    searchable
                  />
                </Table.Td>
                <Table.Td>
                  <NumberInput
                    aria-label={t('security.aggregation.size', { n: i + 1 })}
                    value={rule.min_group_size ?? ''}
                    onChange={(v) =>
                      setAggRules(
                        aggRules.map((r, j) =>
                          j === i
                            ? { ...r, min_group_size: typeof v === 'number' && v >= 2 ? v : null }
                            : r,
                        ),
                      )
                    }
                    min={2}
                    placeholder={t('security.aggregation.noMinimum')}
                    w={120}
                  />
                </Table.Td>
                <Table.Td>
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    aria-label={t('security.aggregation.remove', { n: i + 1 })}
                    onClick={() => setAggRules(aggRules.filter((_, j) => j !== i))}
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        <Group justify="space-between">
          <Button
            variant="subtle"
            leftSection={<IconPlus size={16} />}
            onClick={() => setAggRules([...aggRules, { role_id: null, group_by: [] }])}
          >
            {t('security.aggregation.add')}
          </Button>
          <Button
            leftSection={<IconDeviceFloppy size={16} />}
            onClick={submit}
            loading={save.isPending}
          >
            {t('security.save')}
          </Button>
        </Group>
        {save.error && <Alert color="red">{errorMessage(save.error, t)}</Alert>}
      </Stack>
    </Card>
  )
}

function sourcePatch(source: RowRuleIn['source'], rule: RowRuleIn): Partial<RowRuleIn> {
  const clear = { table_id: null, table_match_column: null, table_value_column: null }
  if (source === 'fixed') return { ...clear, source, attribute: null, values: rule.values ?? [] }
  if (source === 'table') return { source, values: null, attribute: 'username' }
  return { ...clear, source, values: null, attribute: rule.attribute || 'username' }
}

/** Regla con tabla de mapeo: filas de la tabla cuya columna coincide con el atributo del usuario. */
function TableRuleFields({
  n,
  rule,
  tables,
  attributes,
  onChange,
}: {
  n: number
  rule: RowRuleIn
  tables: Security['tables']
  attributes: string[]
  onChange: (patch: Partial<RowRuleIn>) => void
}) {
  const { t } = useTranslation()
  const table = tables.find((x) => x.id === rule.table_id)
  const columns = table?.columns ?? []
  return (
    <Stack gap={4}>
      <Select
        aria-label={t('security.ruleTable', { n })}
        placeholder={t('security.table.table')}
        data={tables.map((x) => ({ value: String(x.id), label: x.name }))}
        value={rule.table_id == null ? null : String(rule.table_id)}
        onChange={(v) =>
          onChange({
            table_id: v ? Number(v) : null,
            table_match_column: null,
            table_value_column: null,
          })
        }
        searchable
        nothingFoundMessage={t('security.table.none')}
      />
      <Group gap={4} wrap="nowrap">
        <Select
          aria-label={t('security.ruleMatch', { n })}
          placeholder={t('security.table.match')}
          data={columns}
          value={rule.table_match_column ?? null}
          onChange={(v) => onChange({ table_match_column: v })}
        />
        <Text size="xs">=</Text>
        <Autocomplete
          aria-label={t('security.ruleAttribute', { n })}
          data={attributes}
          value={rule.attribute ?? ''}
          onChange={(v) => onChange({ attribute: v })}
          placeholder="username"
        />
      </Group>
      <Select
        aria-label={t('security.ruleValueColumn', { n })}
        placeholder={t('security.table.value')}
        data={columns}
        value={rule.table_value_column ?? null}
        onChange={(v) => onChange({ table_value_column: v })}
      />
    </Stack>
  )
}
