import {
  Alert,
  Badge,
  Button,
  Group,
  Modal,
  PasswordInput,
  Stack,
  Table,
  Text,
  TextInput,
} from '@mantine/core'
import { IconAddressBook } from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { type LdapTestResult, useTestLdap } from '../../api/ldap'
import { useInfo } from '../../api/queries'
import { errorMessage } from '../../app/errorMessage'
import { DiagnosisSteps } from '../../components/DiagnosisSteps'

/** Prueba de la configuración LDAP y de un usuario; solo aparece si LDAP está activado. */
export function LdapTestButton() {
  const { t } = useTranslation()
  const info = useInfo()
  const [opened, setOpened] = useState(false)
  if (!info.data?.ldap_enabled) return null
  return (
    <>
      <Button
        variant="default"
        leftSection={<IconAddressBook size={16} />}
        onClick={() => setOpened(true)}
      >
        {t('ldapTest.button')}
      </Button>
      <Modal opened={opened} onClose={() => setOpened(false)} title={t('ldapTest.title')} size="lg">
        {opened && <LdapTestForm onClose={() => setOpened(false)} />}
      </Modal>
    </>
  )
}

function LdapTestForm({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const test = useTestLdap()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const run = () => test.mutate({ username: username.trim() || null, password: password || null })
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        run()
      }}
    >
      <Stack>
        <Text size="sm" c="dimmed">
          {t('ldapTest.intro')}
        </Text>
        <Group grow align="start">
          <TextInput
            label={t('ldapTest.username')}
            description={t('ldapTest.usernameHelp')}
            autoComplete="off"
            value={username}
            onChange={(e) => {
              setUsername(e.currentTarget.value)
              test.reset()
            }}
          />
          <PasswordInput
            label={t('ldapTest.password')}
            description={t('ldapTest.passwordHelp')}
            autoComplete="new-password"
            disabled={!username.trim()}
            value={password}
            onChange={(e) => {
              setPassword(e.currentTarget.value)
              test.reset()
            }}
          />
        </Group>
        {test.isError && (
          <Alert color="red" role="alert">
            {errorMessage(test.error, t)}
          </Alert>
        )}
        {test.data && <LdapTestOutcome result={test.data} />}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t('tokens.done')}
          </Button>
          <Button type="submit" loading={test.isPending}>
            {t('ldapTest.run')}
          </Button>
        </Group>
      </Stack>
    </form>
  )
}

export function LdapTestOutcome({ result }: { result: LdapTestResult }) {
  const { t } = useTranslation()
  const warned = result.steps.some((s) => s.status === 'warning')
  const user = result.user
  return (
    <Stack gap="sm">
      {result.ok ? (
        <Alert
          color={warned ? 'orange' : 'green'}
          title={t(warned ? 'ldapTest.okWarnings' : 'ldapTest.ok', { ms: result.duration_ms })}
        />
      ) : (
        <Alert color="red" role="alert" title={t('ldapTest.failed')}>
          {result.steps.find((s) => s.status === 'failed')?.message}
        </Alert>
      )}
      <DiagnosisSteps steps={result.steps} />
      {user && (
        <Table withRowBorders={false} verticalSpacing={4} aria-label={t('ldapTest.user')}>
          <Table.Tbody>
            <Row label="DN">
              <Text size="sm" style={{ wordBreak: 'break-all' }}>
                {user.dn}
              </Text>
            </Row>
            <Row label={t('ldapTest.displayName')}>{user.display_name}</Row>
            <Row label={t('ldapTest.email')}>{user.email ?? '—'}</Row>
            {Object.entries(user.attributes).map(([name, values]) => (
              <Row key={name} label={name}>
                {values.join(', ') || '—'}
              </Row>
            ))}
            <Row label={t('ldapTest.groups')}>
              <Badges values={user.groups} />
            </Row>
            <Row label={t('ldapTest.roles')}>
              <Badges values={user.roles} color="blue" />
            </Row>
            <Row label={t('ldapTest.exists')}>
              {user.exists ? t('ldapTest.existsYes') : t('ldapTest.existsNo')}
            </Row>
          </Table.Tbody>
        </Table>
      )}
    </Stack>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Table.Tr>
      <Table.Th w={160} fw={500} c="dimmed" style={{ verticalAlign: 'top' }}>
        {label}
      </Table.Th>
      <Table.Td>{children}</Table.Td>
    </Table.Tr>
  )
}

function Badges({ values, color = 'gray' }: { values: string[]; color?: string }) {
  if (values.length === 0) return <>—</>
  return (
    <Group gap={4}>
      {values.map((v) => (
        <Badge key={v} variant="light" color={color} tt="none">
          {v}
        </Badge>
      ))}
    </Group>
  )
}
