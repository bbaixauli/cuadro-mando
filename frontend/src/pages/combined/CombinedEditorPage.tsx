import {
  ActionIcon,
  Alert,
  Button,
  Card,
  Checkbox,
  Group,
  Loader,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  Textarea,
  TextInput,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconEye, IconPlus, IconShare, IconTrash, IconX } from '@tabler/icons-react'
import { type TFunction } from 'i18next'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router'
import {
  type Dataset,
  useDataset,
  useDatasets,
  usePreviewCombined,
  useSaveCombined,
} from '../../api/datasets'
import { errorMessage } from '../../app/errorMessage'
import { ShareModal } from '../../components/ShareModal'
import { NotFoundPage } from '../NotFoundPage'
import { DatasetPanel, ResultTable } from '../queries/DataPanel'
import { DeleteCombinedModal } from './CombinedPage'
import {
  type CombinedForm,
  type Problem,
  type SourceState,
  MAX_SOURCES,
  chooseDataset,
  emptyForm,
  fromDefinition,
  newSource,
  problems,
  removeSource,
  toDefinition,
  updateSource,
} from './combinedForm'
import { PageTitle } from '../../components/PageTitle'
import { FavoriteButton } from '../../components/Favorites'

/** Alta (`/combinados/nuevo`) o detalle de un dataset combinado. */
export function CombinedEditorPage() {
  const { t } = useTranslation()
  const param = useParams().id
  const id = param === undefined || param === 'nuevo' ? null : Number(param)
  const dataset = useDataset(id)
  const datasets = useDatasets()
  if (datasets.isPending || (id !== null && dataset.isPending)) {
    return <Loader size="sm" aria-label={t('explorer.loading')} />
  }
  const error = datasets.error ?? (id !== null ? dataset.error : null)
  if (error) {
    if ('status' in error && error.status === 404) return <NotFoundPage />
    return <Alert color="red">{errorMessage(error, t)}</Alert>
  }
  if (dataset.data && dataset.data.kind !== 'combined') return <NotFoundPage />
  return <Editor key={id ?? 'nuevo'} dataset={dataset.data ?? null} datasets={datasets.data!} />
}

function Editor({ dataset, datasets }: { dataset: Dataset | null; datasets: Dataset[] }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const save = useSaveCombined()
  const [form, setForm] = useState<CombinedForm>(() =>
    dataset?.definition
      ? fromDefinition(dataset.name, dataset.description, dataset.definition, datasets)
      : emptyForm(),
  )
  const [tab, setTab] = useState<string | null>(dataset ? 'data' : 'definition')
  const [sharing, setSharing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const canEdit = dataset === null || dataset.permissions.includes('edit')
  const found = problems(form)

  const submit = () =>
    save.mutate(
      {
        id: dataset?.id,
        body: {
          name: form.name.trim(),
          description: form.description.trim() || null,
          definition: toDefinition(form),
        },
      },
      {
        onSuccess: (saved) => {
          notifications.show({
            color: 'green',
            message: t(dataset ? 'combined.saved' : 'combined.created'),
          })
          if (!dataset) void navigate(`/combinados/${saved.id}`)
        },
      },
    )

  return (
    <Stack>
      <Group justify="space-between" align="flex-start">
        <div>
          <Group gap="xs">
            <PageTitle>{dataset?.name ?? t('combined.new')}</PageTitle>
            {dataset && <FavoriteButton type="dataset" id={dataset.id} name={dataset.name} />}
          </Group>
          {dataset?.description && (
            <Text size="sm" c="dimmed">
              {dataset.description}
            </Text>
          )}
        </div>
        {dataset && canEdit && (
          <Group gap="xs">
            <Button
              variant="default"
              leftSection={<IconShare size={16} />}
              onClick={() => setSharing(true)}
            >
              {t('combined.share')}
            </Button>
            <Button
              variant="subtle"
              color="red"
              leftSection={<IconTrash size={16} />}
              onClick={() => setDeleting(true)}
            >
              {t('combined.delete')}
            </Button>
          </Group>
        )}
      </Group>
      <Tabs value={tab} onChange={setTab} keepMounted={false}>
        <Tabs.List>
          {dataset && <Tabs.Tab value="data">{t('combined.tabs.data')}</Tabs.Tab>}
          <Tabs.Tab value="definition">{t('combined.tabs.definition')}</Tabs.Tab>
        </Tabs.List>
        {dataset && (
          <Tabs.Panel value="data" pt="sm">
            <DatasetPanel
              datasetId={dataset.id}
              canDownload={dataset.permissions.includes('download')}
            />
          </Tabs.Panel>
        )}
        <Tabs.Panel value="definition" pt="sm">
          <fieldset disabled={!canEdit} style={{ border: 0, padding: 0, margin: 0 }}>
            <Stack>
              <Group grow align="flex-start">
                <TextInput
                  label={t('combined.name')}
                  required
                  maxLength={200}
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.currentTarget.value })}
                />
                <Textarea
                  label={t('combined.description')}
                  autosize
                  minRows={1}
                  maxLength={1000}
                  value={form.description}
                  onChange={(e) => setForm({ ...form, description: e.currentTarget.value })}
                />
              </Group>
              <Text size="sm" c="dimmed">
                {t('combined.help')}
              </Text>
              {form.sources.map((source, index) => (
                <SourceCard
                  key={source.key}
                  form={form}
                  source={source}
                  index={index}
                  datasets={datasets}
                  onChange={setForm}
                />
              ))}
              {canEdit && (
                <Group>
                  <Button
                    variant="default"
                    leftSection={<IconPlus size={16} />}
                    disabled={form.sources.length >= MAX_SOURCES}
                    onClick={() =>
                      setForm({ ...form, sources: [...form.sources, newSource(form.sources)] })
                    }
                  >
                    {t('combined.addSource')}
                  </Button>
                </Group>
              )}
              {found.length > 0 && (
                <Alert color="yellow" title={t('combined.problems.title')}>
                  <ul style={{ margin: 0, paddingInlineStart: '1.2em' }}>
                    {found.map((p, i) => (
                      <li key={i}>{problemText(p, t)}</li>
                    ))}
                  </ul>
                </Alert>
              )}
              {save.error && <Alert color="red">{errorMessage(save.error, t)}</Alert>}
              {canEdit && (
                <Preview
                  form={form}
                  ready={found.every((p) => p.code === 'name')}
                  saving={save.isPending}
                  canSave={found.length === 0}
                  saveLabel={t(dataset ? 'combined.save' : 'combined.create')}
                  onSave={submit}
                />
              )}
            </Stack>
          </fieldset>
        </Tabs.Panel>
      </Tabs>
      {dataset && (
        <>
          <ShareModal
            objectType="dataset"
            objectId={dataset.id}
            name={dataset.name}
            opened={sharing}
            onClose={() => setSharing(false)}
          />
          <DeleteCombinedModal
            dataset={deleting ? dataset : null}
            onClose={() => setDeleting(false)}
            onDeleted={() => void navigate('/combinados')}
          />
        </>
      )}
    </Stack>
  )
}

function problemText(p: Problem, t: TFunction) {
  switch (p.code) {
    case 'name':
      return t('combined.problems.name')
    case 'noColumns':
      return t('combined.problems.noColumns')
    case 'emptyName':
      return t('combined.problems.emptyName')
    case 'nameRepeated':
      return t('combined.problems.nameRepeated', { name: p.name })
    default:
      return t(`combined.problems.${p.code}`, { alias: p.alias })
  }
}

function SourceCard({
  form,
  source,
  index,
  datasets,
  onChange,
}: {
  form: CombinedForm
  source: SourceState
  index: number
  datasets: Dataset[]
  onChange: (form: CombinedForm) => void
}) {
  const { t } = useTranslation()
  const earlier = form.sources.slice(0, index)
  const columnsOf = (key: string) =>
    form.sources.find((s) => s.key === key)?.columns.map((c) => c.column) ?? []
  const options = datasets
    .filter((d) => d.kind !== 'combined' && d.columns.length > 0)
    .map((d) => ({ value: String(d.id), label: d.name }))
  const set = (change: Partial<SourceState>) => onChange(updateSource(form, source.key, change))
  const n = index + 1

  return (
    <Card withBorder padding="sm" aria-label={t('combined.sourceCard', { n })}>
      <Stack gap="xs">
        <Group justify="space-between">
          <Text fw={600}>
            {index === 0 ? t('combined.base') : t('combined.joined', { n: index })}
          </Text>
          {index > 0 && form.sources.length > 2 && (
            <ActionIcon
              variant="subtle"
              color="red"
              aria-label={t('combined.removeSource', { n })}
              onClick={() => onChange(removeSource(form, source.key))}
            >
              <IconTrash size={16} />
            </ActionIcon>
          )}
        </Group>
        <Group grow align="flex-start">
          <Select
            label={t('combined.dataset', { n })}
            placeholder={t('combined.datasetPlaceholder')}
            data={options}
            searchable
            value={source.datasetId === null ? null : String(source.datasetId)}
            onChange={(v) => {
              const chosen = datasets.find((d) => String(d.id) === v)
              if (chosen) onChange(chooseDataset(form, source.key, chosen))
            }}
            comboboxProps={{ withinPortal: true }}
          />
          <TextInput
            label={t('combined.alias', { n })}
            description={t('combined.aliasHelp')}
            value={source.alias}
            maxLength={30}
            onChange={(e) => set({ alias: e.currentTarget.value })}
          />
        </Group>
        {index > 0 && (
          <Stack gap={6}>
            <SegmentedControl
              aria-label={t('combined.join', { n })}
              value={source.join}
              onChange={(v) => set({ join: v as SourceState['join'] })}
              data={[
                { value: 'left', label: t('combined.joins.left') },
                { value: 'inner', label: t('combined.joins.inner') },
              ]}
            />
            <Text size="sm">{t('combined.conditions')}</Text>
            {source.on.map((c, i) => {
              const setCondition = (change: Partial<typeof c>) =>
                set({ on: source.on.map((x, j) => (j === i ? { ...x, ...change } : x)) })
              return (
                <Group key={i} gap="xs" wrap="nowrap">
                  <Select
                    aria-label={t('combined.conditionSource', { n, i: i + 1 })}
                    data={earlier.map((s) => ({ value: s.key, label: s.alias }))}
                    value={c.source || null}
                    onChange={(v) => setCondition({ source: v ?? '', column: '' })}
                    w={150}
                    comboboxProps={{ withinPortal: true }}
                  />
                  <Select
                    aria-label={t('combined.conditionColumn', { n, i: i + 1 })}
                    data={columnsOf(c.source)}
                    value={c.column || null}
                    onChange={(v) => setCondition({ column: v ?? '' })}
                    searchable
                    flex={1}
                    comboboxProps={{ withinPortal: true }}
                  />
                  <Text>=</Text>
                  <Select
                    aria-label={t('combined.conditionOther', { n, i: i + 1 })}
                    data={source.columns.map((x) => x.column)}
                    value={c.otherColumn || null}
                    onChange={(v) => setCondition({ otherColumn: v ?? '' })}
                    searchable
                    flex={1}
                    comboboxProps={{ withinPortal: true }}
                  />
                  <ActionIcon
                    variant="subtle"
                    aria-label={t('combined.removeCondition', { n, i: i + 1 })}
                    onClick={() => set({ on: source.on.filter((_, j) => j !== i) })}
                  >
                    <IconX size={16} />
                  </ActionIcon>
                </Group>
              )
            })}
            <Group>
              <Button
                size="xs"
                variant="subtle"
                leftSection={<IconPlus size={14} />}
                onClick={() =>
                  set({
                    on: [
                      ...source.on,
                      {
                        source: earlier.length === 1 ? earlier[0]!.key : '',
                        column: '',
                        otherColumn: '',
                      },
                    ],
                  })
                }
              >
                {t('combined.addCondition')}
              </Button>
            </Group>
          </Stack>
        )}
        {source.columns.length > 0 && (
          <Table
            withRowBorders={false}
            verticalSpacing={2}
            aria-label={t('combined.columns', { n })}
          >
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={40} />
                <Table.Th>{t('combined.column')}</Table.Th>
                <Table.Th>{t('combined.outputName')}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {source.columns.map((c, i) => {
                const setColumn = (change: Partial<typeof c>) =>
                  set({
                    columns: source.columns.map((x, j) => (j === i ? { ...x, ...change } : x)),
                  })
                return (
                  <Table.Tr key={c.column}>
                    <Table.Td>
                      <Checkbox
                        aria-label={t('combined.include', {
                          alias: source.alias,
                          column: c.column,
                        })}
                        checked={c.include}
                        onChange={(e) => setColumn({ include: e.currentTarget.checked })}
                      />
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{c.column}</Text>
                    </Table.Td>
                    <Table.Td>
                      <TextInput
                        size="xs"
                        aria-label={t('combined.rename', { alias: source.alias, column: c.column })}
                        value={c.name}
                        disabled={!c.include}
                        maxLength={128}
                        onChange={(e) => setColumn({ name: e.currentTarget.value })}
                      />
                    </Table.Td>
                  </Table.Tr>
                )
              })}
            </Table.Tbody>
          </Table>
        )}
      </Stack>
    </Card>
  )
}

/** Vista previa de la definición (sin guardar) y botón de guardar. */
function Preview({
  form,
  ready,
  saving,
  canSave,
  saveLabel,
  onSave,
}: {
  form: CombinedForm
  ready: boolean
  saving: boolean
  canSave: boolean
  saveLabel: string
  onSave: () => void
}) {
  const { t } = useTranslation()
  const preview = usePreviewCombined()
  return (
    <Stack>
      <Group>
        <Button
          variant="default"
          leftSection={<IconEye size={16} />}
          disabled={!ready}
          loading={preview.isPending}
          onClick={() => preview.mutate(toDefinition(form))}
        >
          {t('combined.preview')}
        </Button>
        <Button disabled={!canSave} loading={saving} onClick={onSave}>
          {saveLabel}
        </Button>
      </Group>
      {preview.error && <Alert color="red">{errorMessage(preview.error, t)}</Alert>}
      {preview.data && !preview.isPending && (
        <>
          <Text size="sm" c="dimmed">
            {t('combined.previewRows', { count: preview.data.rows.length })}
          </Text>
          <ResultTable
            columns={preview.data.columns}
            rows={preview.data.rows}
            label={t('combined.previewTable')}
          />
        </>
      )}
    </Stack>
  )
}
