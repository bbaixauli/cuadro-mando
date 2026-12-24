import {
  ActionIcon,
  Badge,
  Button,
  Drawer,
  Group,
  Menu,
  Modal,
  Stack,
  Table,
  Tabs,
  Text,
  Tooltip,
} from '@mantine/core'
import {
  IconAlertTriangle,
  IconBinaryTree,
  IconDots,
  IconKey,
  IconPencil,
  IconPlugConnected,
  IconPlus,
  IconServer,
  IconTrash,
  IconDatabase,
  IconSend,
} from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SchemaExplorer } from '../../components/SchemaExplorer'
import { LlmTestButton } from './LlmTest'
import {
  type Connection,
  type Credential,
  type DeliveryTarget,
  type Server,
  useConnections,
  useCredentials,
  useServers,
  useTargets,
  useTestConnection,
  useTestServer,
  useTestTarget,
} from '../../api/connections'
import {
  ConnectionModal,
  CredentialModal,
  type DeleteTarget,
  DeleteModal,
  ServerModal,
  TestResultAlert,
} from './ConnectionModals'
import { TargetModal } from './TargetModal'
import { PageTitle } from '../../components/PageTitle'

type Editing<T> = T | 'new' | null

function RowMenu({ name, children }: { name: string; children: ReactNode }) {
  const { t } = useTranslation()
  return (
    <Menu position="bottom-end" withinPortal>
      <Menu.Target>
        <ActionIcon variant="subtle" aria-label={t('connections.actionsFor', { name })}>
          <IconDots size={16} />
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>{children}</Menu.Dropdown>
    </Menu>
  )
}

function EditDeleteItems({ onEdit, onDelete }: { onEdit: () => void; onDelete: () => void }) {
  const { t } = useTranslation()
  return (
    <>
      <Menu.Item leftSection={<IconPencil size={16} />} onClick={onEdit}>
        {t('connections.edit')}
      </Menu.Item>
      <Menu.Item leftSection={<IconTrash size={16} />} color="red" onClick={onDelete}>
        {t('connections.delete')}
      </Menu.Item>
    </>
  )
}

function Empty({ show }: { show: boolean }) {
  const { t } = useTranslation()
  return show ? (
    <Text c="dimmed" ta="center">
      {t('connections.empty')}
    </Text>
  ) : null
}

export function ConnectionsPage() {
  const { t } = useTranslation()
  const [tab, setTab] = useState<string | null>('connections')
  const [server, setServer] = useState<Editing<Server>>(null)
  const [credential, setCredential] = useState<Editing<Credential>>(null)
  const [connection, setConnection] = useState<Editing<Connection>>(null)
  const [target, setTarget] = useState<Editing<DeliveryTarget>>(null)
  const [deleting, setDeleting] = useState<DeleteTarget | null>(null)
  const [testing, setTesting] = useState<TestTarget | null>(null)
  const [exploring, setExploring] = useState<Connection | null>(null)

  const create = () => {
    if (tab === 'servers') setServer('new')
    else if (tab === 'credentials') setCredential('new')
    else if (tab === 'targets') setTarget('new')
    else setConnection('new')
  }
  const createLabel =
    {
      servers: t('connections.server.create'),
      credentials: t('connections.credential.create'),
      targets: t('connections.target.create'),
    }[tab ?? ''] ?? t('connections.connection.create')

  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('connections.title')}</PageTitle>
        <Group gap="xs">
          <LlmTestButton />
          <Button leftSection={<IconPlus size={16} />} onClick={create}>
            {createLabel}
          </Button>
        </Group>
      </Group>
      <Text c="dimmed" size="sm">
        {t('connections.intro')}
      </Text>

      <Tabs value={tab} onChange={setTab}>
        <Tabs.List>
          <Tabs.Tab value="connections" leftSection={<IconDatabase size={16} />}>
            {t('connections.tabs.connections')}
          </Tabs.Tab>
          <Tabs.Tab value="servers" leftSection={<IconServer size={16} />}>
            {t('connections.tabs.servers')}
          </Tabs.Tab>
          <Tabs.Tab value="credentials" leftSection={<IconKey size={16} />}>
            {t('connections.tabs.credentials')}
          </Tabs.Tab>
          <Tabs.Tab value="targets" leftSection={<IconSend size={16} />}>
            {t('connections.tabs.targets')}
          </Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="connections" pt="md">
          <ConnectionsTable
            onEdit={setConnection}
            onTest={(c) => setTesting({ kind: 'connection', id: c.id, name: c.name })}
            onExplore={setExploring}
            onDelete={(c) => setDeleting({ kind: 'connection', id: c.id, name: c.name })}
          />
        </Tabs.Panel>
        <Tabs.Panel value="servers" pt="md">
          <ServersTable
            onEdit={setServer}
            onTest={(s) => setTesting({ kind: 'server', id: s.id, name: s.name })}
            onDelete={(s) => setDeleting({ kind: 'server', id: s.id, name: s.name })}
          />
        </Tabs.Panel>
        <Tabs.Panel value="credentials" pt="md">
          <CredentialsTable
            onEdit={setCredential}
            onDelete={(c) => setDeleting({ kind: 'credential', id: c.id, name: c.name })}
          />
        </Tabs.Panel>
        <Tabs.Panel value="targets" pt="md">
          <TargetsTable
            onEdit={setTarget}
            onTest={(d) => setTesting({ kind: 'target', id: d.id, name: d.name })}
            onDelete={(d) => setDeleting({ kind: 'target', id: d.id, name: d.name })}
          />
        </Tabs.Panel>
      </Tabs>

      <ServerModal server={server} onClose={() => setServer(null)} />
      <CredentialModal credential={credential} onClose={() => setCredential(null)} />
      <ConnectionModal connection={connection} onClose={() => setConnection(null)} />
      <TargetModal target={target} onClose={() => setTarget(null)} />
      <DeleteModal target={deleting} onClose={() => setDeleting(null)} />
      <TestModal target={testing} onClose={() => setTesting(null)} />
      <Drawer
        opened={exploring !== null}
        onClose={() => setExploring(null)}
        title={`${t('explorer.title')}: ${exploring?.name ?? ''}`}
        position="right"
        size="md"
      >
        {exploring && <SchemaExplorer connectionId={exploring.id} height="calc(100vh - 100px)" />}
      </Drawer>
    </Stack>
  )
}

function ConnectionsTable({
  onEdit,
  onTest,
  onExplore,
  onDelete,
}: {
  onEdit: (c: Connection) => void
  onTest: (c: Connection) => void
  onExplore: (c: Connection) => void
  onDelete: (c: Connection) => void
}) {
  const { t } = useTranslation()
  const connections = useConnections()
  return (
    <>
      <Table.ScrollContainer minWidth={800}>
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('connections.name')}</Table.Th>
              <Table.Th>{t('connections.connection.server')}</Table.Th>
              <Table.Th>{t('connections.connection.credential')}</Table.Th>
              <Table.Th>{t('connections.connection.schema')}</Table.Th>
              <Table.Th />
              <Table.Th aria-label={t('connections.actions')} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {connections.data?.map((c) => (
              <Table.Tr key={c.id}>
                <Table.Td>
                  <Text size="sm">{c.name}</Text>
                  {c.description && (
                    <Text size="xs" c="dimmed">
                      {c.description}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <Text size="sm">{c.server.name}</Text>
                  <Text size="xs" c="dimmed">
                    {t(`connections.server.engines.${c.server.engine}`)} ·{' '}
                    {c.server.base_url ?? `${c.server.host}:${c.server.port}/${c.server.database}`}
                  </Text>
                </Table.Td>
                <Table.Td>
                  {c.credential ? (
                    <>
                      {c.credential.name}{' '}
                      <Text span size="xs" c="dimmed">
                        ({c.credential.username})
                      </Text>
                    </>
                  ) : (
                    '—'
                  )}
                </Table.Td>
                <Table.Td>{c.default_schema ?? '—'}</Table.Td>
                <Table.Td>
                  <Badge color={c.is_active ? 'green' : 'gray'} variant="light">
                    {c.is_active
                      ? t('connections.connection.active')
                      : t('connections.connection.inactive')}
                  </Badge>
                </Table.Td>
                <Table.Td>
                  <RowMenu name={c.name}>
                    <Menu.Item
                      leftSection={<IconPlugConnected size={16} />}
                      onClick={() => onTest(c)}
                    >
                      {t('connections.test')}
                    </Menu.Item>
                    <Menu.Item
                      leftSection={<IconBinaryTree size={16} />}
                      disabled={!c.is_active}
                      onClick={() => onExplore(c)}
                    >
                      {t('explorer.title')}
                    </Menu.Item>
                    <EditDeleteItems onEdit={() => onEdit(c)} onDelete={() => onDelete(c)} />
                  </RowMenu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Empty show={connections.data?.length === 0} />
    </>
  )
}

function ServersTable({
  onEdit,
  onTest,
  onDelete,
}: {
  onEdit: (s: Server) => void
  onTest: (s: Server) => void
  onDelete: (s: Server) => void
}) {
  const { t } = useTranslation()
  const servers = useServers()
  return (
    <>
      <Table.ScrollContainer minWidth={800}>
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('connections.name')}</Table.Th>
              <Table.Th>{t('connections.server.engine')}</Table.Th>
              <Table.Th>{t('connections.server.host')}</Table.Th>
              <Table.Th>{t('connections.server.tls')}</Table.Th>
              <Table.Th>{t('connections.tabs.connections')}</Table.Th>
              <Table.Th aria-label={t('connections.actions')} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {servers.data?.map((s) => (
              <Table.Tr key={s.id}>
                <Table.Td>{s.name}</Table.Td>
                <Table.Td>{t(`connections.server.engines.${s.engine}`)}</Table.Td>
                <Table.Td>{s.base_url ?? `${s.host}:${s.port}/${s.database}`}</Table.Td>
                <Table.Td>
                  <Group gap={4}>
                    <Text size="sm">{t(`connections.server.tlsModes.${s.tls_mode}`)}</Text>
                    {s.insecure && (
                      <Tooltip label={t('connections.server.insecureHelp')} multiline w={260}>
                        <Badge
                          color="orange"
                          variant="light"
                          leftSection={<IconAlertTriangle size={12} />}
                        >
                          {t('connections.server.insecure')}
                        </Badge>
                      </Tooltip>
                    )}
                    {s.ca_cert && <Badge variant="outline">{t('connections.server.hasCa')}</Badge>}
                  </Group>
                </Table.Td>
                <Table.Td>{t('connections.usedBy', { count: s.connection_count })}</Table.Td>
                <Table.Td>
                  <RowMenu name={s.name}>
                    <Menu.Item
                      leftSection={<IconPlugConnected size={16} />}
                      onClick={() => onTest(s)}
                    >
                      {t('connections.server.test')}
                    </Menu.Item>
                    <EditDeleteItems onEdit={() => onEdit(s)} onDelete={() => onDelete(s)} />
                  </RowMenu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Empty show={servers.data?.length === 0} />
    </>
  )
}

function CredentialsTable({
  onEdit,
  onDelete,
}: {
  onEdit: (c: Credential) => void
  onDelete: (c: Credential) => void
}) {
  const { t } = useTranslation()
  const credentials = useCredentials()
  return (
    <>
      <Table.ScrollContainer minWidth={700}>
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('connections.name')}</Table.Th>
              <Table.Th>{t('connections.credential.username')}</Table.Th>
              <Table.Th>{t('connections.tabs.connections')}</Table.Th>
              <Table.Th aria-label={t('connections.actions')} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {credentials.data?.map((c) => (
              <Table.Tr key={c.id}>
                <Table.Td>
                  <Text size="sm">{c.name}</Text>
                  {c.kind === 'ssh_key' && (
                    <Badge variant="outline">{t('connections.credential.sshBadge')}</Badge>
                  )}
                  {c.needs_rotation && (
                    <Badge color="yellow" variant="light">
                      {t('connections.credential.needsRotation')}
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td>{c.username}</Table.Td>
                <Table.Td>
                  {t('connections.usedBy', { count: c.connection_count })}
                  {c.target_count > 0 && (
                    <Text size="xs" c="dimmed">
                      {t('connections.target.usedBy', { count: c.target_count })}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <RowMenu name={c.name}>
                    <EditDeleteItems onEdit={() => onEdit(c)} onDelete={() => onDelete(c)} />
                  </RowMenu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Empty show={credentials.data?.length === 0} />
    </>
  )
}

function TargetsTable({
  onEdit,
  onTest,
  onDelete,
}: {
  onEdit: (d: DeliveryTarget) => void
  onTest: (d: DeliveryTarget) => void
  onDelete: (d: DeliveryTarget) => void
}) {
  const { t } = useTranslation()
  const targets = useTargets()
  return (
    <>
      <Text c="dimmed" size="sm" mb="sm">
        {t('connections.target.intro')}
      </Text>
      <Table.ScrollContainer minWidth={800}>
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('connections.name')}</Table.Th>
              <Table.Th>{t('connections.target.kind')}</Table.Th>
              <Table.Th>{t('connections.target.address')}</Table.Th>
              <Table.Th>{t('connections.connection.credential')}</Table.Th>
              <Table.Th>{t('connections.target.deliveries')}</Table.Th>
              <Table.Th />
              <Table.Th aria-label={t('connections.actions')} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {targets.data?.map((d) => (
              <Table.Tr key={d.id}>
                <Table.Td>
                  <Text size="sm">{d.name}</Text>
                  {d.description && (
                    <Text size="xs" c="dimmed">
                      {d.description}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>{t(`deliveries.kinds.${d.kind}`)}</Table.Td>
                <Table.Td>
                  <Text size="sm" ff="monospace">
                    {d.address}
                  </Text>
                </Table.Td>
                <Table.Td>
                  {d.credential ? (
                    <>
                      {d.credential.name}{' '}
                      <Text span size="xs" c="dimmed">
                        ({d.credential.username})
                      </Text>
                    </>
                  ) : (
                    '—'
                  )}
                </Table.Td>
                <Table.Td>
                  {t('connections.target.deliveryCount', { count: d.delivery_count })}
                </Table.Td>
                <Table.Td>
                  <Badge color={d.is_active ? 'green' : 'gray'} variant="light">
                    {d.is_active
                      ? t('connections.target.active')
                      : t('connections.target.inactive')}
                  </Badge>
                </Table.Td>
                <Table.Td>
                  <RowMenu name={d.name}>
                    <Menu.Item
                      leftSection={<IconPlugConnected size={16} />}
                      onClick={() => onTest(d)}
                    >
                      {t('connections.target.test')}
                    </Menu.Item>
                    <EditDeleteItems onEdit={() => onEdit(d)} onDelete={() => onDelete(d)} />
                  </RowMenu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Empty show={targets.data?.length === 0} />
    </>
  )
}

/** Qué se prueba desde la lista: una conexión, un servidor o un destino guardados. */
interface TestTarget {
  kind: 'connection' | 'server' | 'target'
  id: number
  name: string
}

function TestModal({ target, onClose }: { target: TestTarget | null; onClose: () => void }) {
  const { t } = useTranslation()
  const connectionTest = useTestConnection()
  const serverTest = useTestServer()
  const targetTest = useTestTarget()
  const tests = { connection: connectionTest, server: serverTest, target: targetTest }
  const test = tests[target?.kind ?? 'connection']
  const [tested, setTested] = useState<TestTarget | null>(null)
  if (target && tested !== target) {
    setTested(target)
    tests[target.kind].mutate(target.id)
  }
  const close = () => {
    setTested(null)
    connectionTest.reset()
    serverTest.reset()
    targetTest.reset()
    onClose()
  }
  const title = {
    connection: t('connections.test'),
    server: t('connections.server.test'),
    target: t('connections.target.test'),
  }[target?.kind ?? 'connection']
  return (
    <Modal
      opened={target !== null}
      onClose={close}
      title={`${title}: ${target?.name ?? ''}`}
      size="lg"
    >
      <Stack>
        {test.isPending && <Text>{t('connections.testing')}</Text>}
        <TestResultAlert result={test.data} subject={target?.kind} />
        {test.isError && (
          <TestResultAlert
            result={{ ok: false, duration_ms: 0, error: String(test.error.message) }}
            subject={target?.kind}
          />
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={close}>
            {t('tokens.done')}
          </Button>
        </Group>
      </Stack>
    </Modal>
  )
}
