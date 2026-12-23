import {
  Alert,
  Badge,
  Button,
  Group,
  List,
  Modal,
  MultiSelect,
  Stack,
  Text,
  TextInput,
  Textarea,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconAlertTriangle, IconSparkles } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { useAssistDashboard } from '../../api/assistant'
import { useCreateDashboard } from '../../api/dashboards'
import { useDatasets } from '../../api/datasets'
import { useLlmStatus } from '../../api/llm'
import { errorMessage } from '../../app/errorMessage'

const MAX_DATASETS = 10

/** Asistente de cuadros: descripción y datasets → propuesta que se abre en el editor. */
export function DashboardAssistant({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const datasets = useDatasets(opened)
  const assist = useAssistDashboard()
  const llm = useLlmStatus()
  const examples = llm.data?.data.example_values ?? 0
  const create = useCreateDashboard()
  const [picked, setPicked] = useState<string[]>([])
  const [prompt, setPrompt] = useState('')
  const [name, setName] = useState('')

  // Solo datasets con datos: sin columnas no hay nada que proponer.
  const options = (datasets.data ?? [])
    .filter((d) => d.columns.length > 0)
    .map((d) => ({ value: String(d.id), label: d.name }))

  const generate = () =>
    assist.mutate(
      { prompt, dataset_ids: picked.map(Number) },
      { onSuccess: (result) => setName(result.name) },
    )

  const close = () => {
    assist.reset()
    create.reset()
    onClose()
  }

  const result = assist.data
  const open = () => {
    if (!result) return
    create.mutate(
      { name: name.trim(), description: result.description || null, spec: result.spec },
      {
        onSuccess: (created) => {
          notifications.show({ color: 'green', message: t('dashboards.assistant.created') })
          close()
          void navigate(`/cuadros/${created.id}/editar`)
        },
      },
    )
  }

  return (
    <Modal opened={opened} onClose={close} title={t('dashboards.assistant.title')} size="xl">
      <Stack>
        <Text size="sm" c="dimmed">
          {t('dashboards.assistant.intro')}{' '}
          {examples > 0
            ? t('dashboards.assistant.dataLocal', { count: examples })
            : t('dashboards.assistant.dataStrict')}
        </Text>
        <MultiSelect
          label={t('dashboards.assistant.datasets')}
          description={t('dashboards.assistant.datasetsHelp', { max: MAX_DATASETS })}
          data={options}
          value={picked}
          onChange={setPicked}
          searchable
          maxValues={MAX_DATASETS}
          nothingFoundMessage={t('dashboards.assistant.noDatasets')}
        />
        <Textarea
          label={t('dashboards.assistant.prompt')}
          placeholder={t('dashboards.assistant.promptPlaceholder')}
          value={prompt}
          onChange={(e) => setPrompt(e.currentTarget.value)}
          autosize
          minRows={3}
          maxLength={4000}
        />
        <Group justify="flex-end">
          <Button
            leftSection={<IconSparkles size={16} />}
            onClick={generate}
            loading={assist.isPending}
            disabled={picked.length === 0 || prompt.trim().length < 3}
          >
            {t('dashboards.assistant.generate')}
          </Button>
        </Group>

        {assist.error && <Alert color="red">{errorMessage(assist.error, t)}</Alert>}
        {result && (
          <Stack gap="xs">
            {result.issues.length > 0 && (
              <Alert
                color="yellow"
                icon={<IconAlertTriangle size={18} />}
                title={t('dashboards.assistant.review')}
              >
                <Stack gap={2}>
                  {result.issues.map((issue) => (
                    <Text key={issue} size="sm">
                      {issue}
                    </Text>
                  ))}
                </Stack>
              </Alert>
            )}
            <TextInput
              label={t('dashboards.name')}
              value={name}
              onChange={(e) => setName(e.currentTarget.value)}
              required
              maxLength={200}
            />
            {result.explanation && <Text size="sm">{result.explanation}</Text>}
            <Text size="sm" fw={500}>
              {t('dashboards.assistant.components', { count: result.spec.components?.length ?? 0 })}
            </Text>
            <List size="sm" spacing={4} aria-label={t('dashboards.assistant.componentsList')}>
              {(result.spec.components ?? []).map((component) => (
                <List.Item key={component.id}>
                  <Group gap="xs">
                    <Badge variant="light" size="sm">
                      {t(`dashboards.types.${component.type}`)}
                    </Badge>
                    <Text size="sm">{component.title || component.id}</Text>
                  </Group>
                </List.Item>
              ))}
            </List>
            {(result.spec.filters?.length ?? 0) > 0 && (
              <Text size="sm" c="dimmed">
                {t('dashboards.assistant.filters', {
                  names: (result.spec.filters ?? []).map((f) => f.label).join(', '),
                })}
              </Text>
            )}
            <Text size="xs" c="dimmed">
              {t('dashboards.assistant.notCreated', { model: result.model })}
              {result.example_datasets > 0 &&
                ` ${t('dashboards.assistant.examples', { count: result.example_datasets })}`}
            </Text>
            {create.error && <Alert color="red">{errorMessage(create.error, t)}</Alert>}
            <Group justify="flex-end">
              <Button variant="default" onClick={close}>
                {t('common.cancel')}
              </Button>
              <Button onClick={open} loading={create.isPending} disabled={!name.trim()}>
                {t('dashboards.assistant.open')}
              </Button>
            </Group>
          </Stack>
        )}
      </Stack>
    </Modal>
  )
}
