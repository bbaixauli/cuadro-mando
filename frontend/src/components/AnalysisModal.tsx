import { Alert, Button, Group, List, Modal, Paper, Stack, Text, Textarea } from '@mantine/core'
import { IconInfoCircle, IconSparkles } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { type AnalysisTarget, useAnalyze } from '../api/assistant'
import { useDataset } from '../api/datasets'
import { useLlmStatus } from '../api/llm'
import { errorMessage } from '../app/errorMessage'
import { MarkdownText } from '../charts/MarkdownText'

/** Análisis con LLM de un dataset o un cuadro: pregunta opcional, resultado y qué se envió. */
export function AnalysisModal({
  target,
  title,
  opened,
  onClose,
}: {
  target: AnalysisTarget
  title: string
  opened: boolean
  onClose: () => void
}) {
  const { t, i18n } = useTranslation()
  const analyze = useAnalyze(target)
  const [question, setQuestion] = useState('')
  const number = new Intl.NumberFormat(i18n.language)
  const close = () => {
    analyze.reset()
    onClose()
  }
  const result = analyze.data
  const sent = result?.sent
  const limits = useLlmStatus().data?.data

  return (
    <Modal opened={opened} onClose={close} title={t('analysis.title', { title })} size="xl">
      <Stack>
        <Text size="sm" c="dimmed">
          {target.kind === 'dataset'
            ? t('analysis.introDataset', { rows: limits?.sample_rows ?? 20 })
            : t('analysis.introDashboard', { rows: limits?.component_rows ?? 50 })}
        </Text>
        <Textarea
          label={t('analysis.question')}
          placeholder={t('analysis.questionPlaceholder')}
          value={question}
          onChange={(e) => setQuestion(e.currentTarget.value)}
          autosize
          minRows={2}
          maxLength={2000}
        />
        <Group justify="flex-end">
          <Button
            leftSection={<IconSparkles size={16} />}
            onClick={() => analyze.mutate(question.trim() || null)}
            loading={analyze.isPending}
          >
            {t('analysis.run')}
          </Button>
        </Group>
        {analyze.error && <Alert color="red">{errorMessage(analyze.error, t)}</Alert>}
        {result && sent && (
          <Stack gap="xs">
            <Paper withBorder p="sm" aria-label={t('analysis.result')}>
              <MarkdownText text={result.analysis} />
            </Paper>
            {result.truncated && (
              <Text size="xs" c="orange">
                {t('analysis.replyTruncated')}
              </Text>
            )}
            <Alert color="gray" icon={<IconInfoCircle size={18} />} title={t('analysis.sent')}>
              <List size="xs" spacing={2}>
                <List.Item>
                  {target.kind === 'dataset'
                    ? t('analysis.sentRows', { rows: number.format(sent.rows ?? 0) })
                    : t('analysis.sentComponentRows', { rows: number.format(sent.rows ?? 0) })}
                </List.Item>
                {sent.sample_rows > 0 && (
                  <List.Item>{t('analysis.sentSample', { count: sent.sample_rows })}</List.Item>
                )}
                {sent.masked.length > 0 && (
                  <List.Item>
                    {t('analysis.sentMasked', { names: sent.masked.join(', ') })}
                  </List.Item>
                )}
                {sent.skipped.length > 0 && (
                  <List.Item>
                    {t('analysis.sentSkipped', { names: sent.skipped.join(', ') })}
                  </List.Item>
                )}
                {sent.notes.map((note) => (
                  <List.Item key={note}>{note}</List.Item>
                ))}
                <List.Item>{t('analysis.model', { model: result.model })}</List.Item>
              </List>
            </Alert>
          </Stack>
        )}
      </Stack>
    </Modal>
  )
}

/** «Analizar con LLM» de un dataset: solo si el análisis está activado y el dataset lo permite. */
export function AnalyzeDatasetButton({ datasetId }: { datasetId: number }) {
  const { t } = useTranslation()
  const llm = useLlmStatus()
  const canAnalyze = llm.data?.use_cases.analysis === true
  const dataset = useDataset(datasetId, canAnalyze)
  const [opened, setOpened] = useState(false)
  if (!canAnalyze || !dataset.data?.llm_allowed) return null
  return (
    <>
      <Button
        size="xs"
        variant="light"
        leftSection={<IconSparkles size={14} />}
        onClick={() => setOpened(true)}
      >
        {t('analysis.open')}
      </Button>
      {opened && (
        <AnalysisModal
          target={{ kind: 'dataset', id: datasetId }}
          title={dataset.data.name}
          opened
          onClose={() => setOpened(false)}
        />
      )}
    </>
  )
}
