import { Alert, Button, Group, Modal, Stack, Text } from '@mantine/core'
import { IconAlertTriangle, IconCheck, IconSparkles } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { type LlmTestResult, useLlmStatus, useTestLlm } from '../../api/llm'
import { errorMessage } from '../../app/errorMessage'
import { DiagnosisSteps } from '../../components/DiagnosisSteps'

/** Prueba de la conexión con el LLM (LiteLLM); solo aparece si está activado. */
export function LlmTestButton() {
  const { t } = useTranslation()
  const status = useLlmStatus()
  const test = useTestLlm()
  const [opened, setOpened] = useState(false)
  if (!status.data?.enabled) return null

  const open = () => {
    setOpened(true)
    test.mutate()
  }
  const close = () => {
    setOpened(false)
    test.reset()
  }
  const result = test.data
  return (
    <>
      <Button variant="default" leftSection={<IconSparkles size={16} />} onClick={open}>
        {t('llm.test')}
      </Button>
      <Modal opened={opened} onClose={close} title={t('llm.test')} size="lg">
        <Stack>
          {test.isPending && <Text>{t('llm.testing')}</Text>}
          {result && <LlmTestOutcome result={result} />}
          {test.isError && (
            <Alert color="red" icon={<IconAlertTriangle size={18} />} title={t('llm.testFailed')}>
              {errorMessage(test.error, t)}
            </Alert>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={close}>
              {t('tokens.done')}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  )
}

/** Resultado de una prueba del LLM: resumen y pasos. */
export function LlmTestOutcome({ result }: { result: LlmTestResult }) {
  const { t } = useTranslation()
  const warned = result.steps.some((s) => s.status === 'warning')
  return (
    <>
      {result.ok ? (
        <Alert
          color={warned ? 'orange' : 'green'}
          icon={<IconCheck size={18} />}
          title={t(warned ? 'llm.testWarnings' : 'llm.testOk')}
        >
          {result.model &&
            t('llm.testDetail', {
              model: result.model,
              ms: result.duration_ms,
              tokens: result.total_tokens ?? '—',
            })}
        </Alert>
      ) : (
        <Alert
          color="red"
          icon={<IconAlertTriangle size={18} />}
          title={t('llm.testFailed')}
          role="alert"
        >
          {result.steps.find((s) => s.status === 'failed')?.message}
        </Alert>
      )}
      <DiagnosisSteps steps={result.steps} />
    </>
  )
}
