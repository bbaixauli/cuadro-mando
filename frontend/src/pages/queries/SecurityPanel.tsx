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
import type { QueryDetail } from '../../api/savedQueries'
import {
  type AggRuleIn,
  type RowRuleIn,
  type Security,
  useSaveSecurity,
  useSecurity,
} from '../../api/security'
import { useSharing } from '../../api/sharing'
import { errorMessage } from '../../app/errorMessage'

const ALL = 'all'

/** Seguridad de fila del dataset de una consulta (solo quien la edita). */
export function SecurityPanel({ query }: { query: QueryDetail }) {
  const { t } = useTranslation()
  const datasetId = query.dataset_id
  if (datasetId === null) return <Text c="dimmed">{t('security.noDataset')}</Text>
  return <SecurityLoader datasetId={datasetId} queryId={query.id} />
}

function SecurityLoader({ datasetId, queryId }: { datasetId: number; queryId: number }) {
  const { t } = useTranslation()
  const security = useSecurity(datasetId)
  const sharing = useSharing('query', queryId)
  if (security.isPending || sharing.isPending) {
    return <Loader size="sm" aria-label={t('schedule.loading')} />
  }
  if (security.error) return <Alert color="red">{errorMessage(security.error, t)}</Alert>
  const roles = (sharing.data?.roles ?? []).map((r) => ({ value: String(r.id), label: r.name }))
  return (
    <SecurityForm
      key={JSON.stringify(security.data)}
      datasetId={datasetId}
      initial={security.data}
      roles={roles}
    />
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
        <Title order={4}>{t('security.title')}</Title>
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
                    ]}
                    value={rule.source}
                    onChange={(v) =>
                      update(
                        i,
                        v === 'fixed'
                          ? { source: 'fixed', attribute: null, values: rule.values ?? [] }
                          : { source: 'attribute', values: null, attribute: rule.attribute ?? '' },
                      )
                    }
                  />
                </Table.Td>
                <Table.Td>
                  {rule.source === 'attribute' ? (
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

        <Title order={5} mt="md">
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
