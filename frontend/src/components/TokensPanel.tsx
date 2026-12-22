import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Checkbox,
  Code,
  CopyButton,
  Group,
  Modal,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { useForm } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import { IconCheck, IconCopy, IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  type Token,
  type TokenCreated,
  type TokenOwner,
  type TokenScope,
  useCreateToken,
  useRevokeToken,
  useTokens,
} from '../api/tokens'
import { FormActions, FormError } from './FormParts'

const SCOPES: TokenScope[] = ['read', 'upload']
const EXPIRY_DAYS = ['30', '90', '180', '365']

function formatDate(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString('es-ES') : '—'
}

const STATUS_COLOR: Record<Token['status'], string> = {
  active: 'green',
  expired: 'gray',
  revoked: 'red',
}

/** Lista de tokens de API con alta y revocación (propios o de una cuenta de servicio). */
export function TokensPanel({ owner }: { owner: TokenOwner }) {
  const { t } = useTranslation()
  const tokens = useTokens(owner)
  const revoke = useRevokeToken(owner)
  const [creating, setCreating] = useState(false)
  const [created, setCreated] = useState<TokenCreated | null>(null)

  return (
    <Stack>
      <Group justify="flex-end">
        <Button leftSection={<IconPlus size={16} />} onClick={() => setCreating(true)}>
          {t('tokens.create')}
        </Button>
      </Group>
      <Table.ScrollContainer minWidth={720}>
        <Table striped>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('tokens.name')}</Table.Th>
              <Table.Th>{t('tokens.scopes')}</Table.Th>
              <Table.Th>{t('tokens.status')}</Table.Th>
              <Table.Th>{t('tokens.expires')}</Table.Th>
              <Table.Th>{t('tokens.lastUsed')}</Table.Th>
              <Table.Th aria-label={t('tokens.actions')} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {tokens.data?.map((token) => (
              <Table.Tr key={token.id}>
                <Table.Td>
                  <Text size="sm">{token.name}</Text>
                  <Code>{token.prefix}…</Code>
                </Table.Td>
                <Table.Td>
                  <Group gap={4}>
                    {token.scopes.map((s) => (
                      <Badge key={s} variant="light">
                        {t(`tokens.scopeNames.${s}`)}
                      </Badge>
                    ))}
                  </Group>
                </Table.Td>
                <Table.Td>
                  <Badge color={STATUS_COLOR[token.status]} variant="light">
                    {t(`tokens.statuses.${token.status}`)}
                  </Badge>
                </Table.Td>
                <Table.Td>{formatDate(token.expires_at)}</Table.Td>
                <Table.Td>
                  {formatDate(token.last_used_at)}
                  {token.last_used_ip && (
                    <Text size="xs" c="dimmed">
                      {token.last_used_ip}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  {token.status === 'active' && (
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label={t('tokens.revokeNamed', { name: token.name })}
                      loading={revoke.isPending && revoke.variables === token.id}
                      onClick={() =>
                        revoke.mutate(token.id, {
                          onSuccess: () =>
                            notifications.show({ color: 'green', message: t('tokens.revoked') }),
                        })
                      }
                    >
                      <IconTrash size={16} />
                    </ActionIcon>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {tokens.data?.length === 0 && <Text c="dimmed">{t('tokens.empty')}</Text>}

      <CreateTokenModal
        owner={owner}
        opened={creating}
        onClose={() => setCreating(false)}
        onCreated={(token) => {
          setCreating(false)
          setCreated(token)
        }}
      />
      <CreatedTokenModal token={created} onClose={() => setCreated(null)} />
    </Stack>
  )
}

function CreateTokenModal({
  owner,
  opened,
  onClose,
  onCreated,
}: {
  owner: TokenOwner
  opened: boolean
  onClose: () => void
  onCreated: (token: TokenCreated) => void
}) {
  const { t } = useTranslation()
  const create = useCreateToken(owner)
  const form = useForm({
    initialValues: { name: '', scopes: ['read'] as TokenScope[], expires_in_days: '90' },
    validate: {
      name: (v) => (v.trim() ? null : t('auth.required')),
      scopes: (v) => (v.length ? null : t('tokens.scopeRequired')),
    },
  })
  const close = () => {
    form.reset()
    create.reset()
    onClose()
  }

  return (
    <Modal opened={opened} onClose={close} title={t('tokens.create')}>
      <form
        onSubmit={form.onSubmit((values) =>
          create.mutate(
            {
              name: values.name.trim(),
              scopes: values.scopes,
              expires_in_days: Number(values.expires_in_days),
            },
            {
              onSuccess: (token) => {
                form.reset()
                onCreated(token)
              },
            },
          ),
        )}
      >
        <Stack>
          <FormError error={create.error} />
          <TextInput
            label={t('tokens.name')}
            description={t('tokens.nameHelp')}
            {...form.getInputProps('name')}
          />
          <Checkbox.Group label={t('tokens.scopes')} {...form.getInputProps('scopes')}>
            <Stack gap="xs" mt="xs">
              {SCOPES.map((s) => (
                <Checkbox
                  key={s}
                  value={s}
                  label={t(`tokens.scopeNames.${s}`)}
                  description={t(`tokens.scopeHelp.${s}`)}
                />
              ))}
            </Stack>
          </Checkbox.Group>
          <Select
            label={t('tokens.expiresIn')}
            data={EXPIRY_DAYS.map((d) => ({
              value: d,
              label: t('tokens.days', { count: Number(d) }),
            }))}
            allowDeselect={false}
            {...form.getInputProps('expires_in_days')}
          />
          <FormActions onCancel={close} loading={create.isPending} />
        </Stack>
      </form>
    </Modal>
  )
}

/** Muestra el valor del token recién creado: es la única vez que se puede ver. */
function CreatedTokenModal({
  token,
  onClose,
}: {
  token: TokenCreated | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  return (
    <Modal opened={token !== null} onClose={onClose} title={t('tokens.createdTitle')} size="lg">
      {token && (
        <Stack>
          <Alert color="yellow">{t('tokens.copyNow')}</Alert>
          <Group wrap="nowrap" align="center">
            <Code block style={{ flex: 1, wordBreak: 'break-all' }} aria-label={t('tokens.value')}>
              {token.token}
            </Code>
            <CopyButton value={token.token}>
              {({ copied, copy }) => (
                <Tooltip label={copied ? t('tokens.copied') : t('tokens.copy')}>
                  <ActionIcon variant="light" onClick={copy} aria-label={t('tokens.copy')}>
                    {copied ? <IconCheck size={16} /> : <IconCopy size={16} />}
                  </ActionIcon>
                </Tooltip>
              )}
            </CopyButton>
          </Group>
          <Text size="sm" c="dimmed">
            {t('tokens.usage')} <Code>Authorization: Bearer {token.prefix}_…</Code>
          </Text>
          <Group justify="flex-end">
            <Button onClick={onClose}>{t('tokens.done')}</Button>
          </Group>
        </Stack>
      )}
    </Modal>
  )
}
