import {
  ActionIcon,
  Badge,
  Button,
  Group,
  Menu,
  Pagination,
  Stack,
  Table,
  Text,
  TextInput,
} from '@mantine/core'
import { useDebouncedValue, useDisclosure } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import {
  IconApi,
  IconDots,
  IconEye,
  IconKey,
  IconLockOpen,
  IconPencil,
  IconPlus,
  IconRobot,
  IconSearch,
} from '@tabler/icons-react'
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LdapTestButton } from './LdapTest'
import { useNavigate } from 'react-router'
import { type User, useMe } from '../../api/auth'
import { useUnlockUser, useUsers } from '../../api/users'
import { startViewAs } from '../../api/viewAs'
import { errorMessage } from '../../app/errorMessage'
import {
  CreateServiceAccountModal,
  CreateUserModal,
  EditUserModal,
  SetPasswordModal,
  UserTokensModal,
} from './UserModals'
import { PageTitle } from '../../components/PageTitle'

const PAGE_SIZE = 25

export function UsersPage() {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const [q] = useDebouncedValue(search, 300)
  const [page, setPage] = useState(1)
  const users = useUsers({ q, offset: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE })
  const unlock = useUnlockUser()
  const me = useMe().data?.user
  const isSuperuser = me?.is_superuser ?? false
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const viewAs = async (user: User) => {
    try {
      await startViewAs(user.id)
    } catch (error) {
      notifications.show({ color: 'red', message: errorMessage(error, t) })
      return
    }
    await queryClient.resetQueries()
    notifications.show({ message: t('viewAs.started', { name: user.display_name }) })
    await navigate('/')
  }
  const [createOpened, createModal] = useDisclosure()
  const [serviceOpened, serviceModal] = useDisclosure()
  const [tokensFor, setTokensFor] = useState<User | null>(null)
  const [editing, setEditing] = useState<User | null>(null)
  const [passwordFor, setPasswordFor] = useState<User | null>(null)
  const totalPages = Math.max(1, Math.ceil((users.data?.total ?? 0) / PAGE_SIZE))

  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('users.title')}</PageTitle>
        <Group gap="xs">
          <LdapTestButton />
          <Button
            variant="default"
            leftSection={<IconRobot size={16} />}
            onClick={serviceModal.open}
          >
            {t('users.createService')}
          </Button>
          <Button leftSection={<IconPlus size={16} />} onClick={createModal.open}>
            {t('users.create')}
          </Button>
        </Group>
      </Group>

      <TextInput
        aria-label={t('users.search')}
        placeholder={t('users.search')}
        leftSection={<IconSearch size={16} />}
        value={search}
        onChange={(e) => {
          setSearch(e.currentTarget.value)
          setPage(1)
        }}
        maw={400}
      />

      <Table.ScrollContainer minWidth={900}>
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('users.username')}</Table.Th>
              <Table.Th>{t('users.displayName')}</Table.Th>
              <Table.Th>{t('users.source')}</Table.Th>
              <Table.Th>{t('users.roles')}</Table.Th>
              <Table.Th>{t('users.status')}</Table.Th>
              <Table.Th>{t('users.lastLogin')}</Table.Th>
              <Table.Th aria-label={t('users.actions')} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {users.data?.items.map((user) => (
              <Table.Tr key={user.id}>
                <Table.Td>{user.username}</Table.Td>
                <Table.Td>
                  <Text size="sm">{user.display_name}</Text>
                  {user.email && (
                    <Text size="xs" c="dimmed">
                      {user.email}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  {t(`users.sources.${user.auth_source as 'local' | 'ldap' | 'service'}`)}
                </Table.Td>
                <Table.Td>
                  {user.roles.length ? (
                    <Group gap={4}>
                      {user.roles.map((role) => (
                        <Badge key={role.id} variant="outline">
                          {role.name}
                        </Badge>
                      ))}
                    </Group>
                  ) : (
                    <Text size="sm" c="dimmed">
                      {t('users.noRoles')}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <Group gap={4}>
                    <Badge color={user.is_active ? 'green' : 'gray'} variant="light">
                      {user.is_active ? t('users.active') : t('users.inactive')}
                    </Badge>
                    {user.locked && (
                      <Badge color="red" variant="light">
                        {t('users.locked')}
                      </Badge>
                    )}
                    {user.is_superuser && (
                      <Badge color="violet" variant="light">
                        {t('users.superuser')}
                      </Badge>
                    )}
                  </Group>
                </Table.Td>
                <Table.Td>
                  {user.last_login_at
                    ? new Date(user.last_login_at).toLocaleString('es-ES')
                    : t('users.never')}
                </Table.Td>
                <Table.Td>
                  {/* Los superusuarios solo los modifica otro superusuario */}
                  {(isSuperuser || !user.is_superuser) && (
                    <Menu position="bottom-end" withinPortal>
                      <Menu.Target>
                        <ActionIcon
                          variant="subtle"
                          aria-label={`${t('users.actions')}: ${user.username}`}
                        >
                          <IconDots size={16} />
                        </ActionIcon>
                      </Menu.Target>
                      <Menu.Dropdown>
                        <Menu.Item
                          leftSection={<IconPencil size={16} />}
                          onClick={() => setEditing(user)}
                        >
                          {t('users.edit')}
                        </Menu.Item>
                        {user.auth_source === 'local' && (
                          <Menu.Item
                            leftSection={<IconKey size={16} />}
                            onClick={() => setPasswordFor(user)}
                          >
                            {t('users.setPassword')}
                          </Menu.Item>
                        )}
                        {user.auth_source === 'service' && (
                          <Menu.Item
                            leftSection={<IconApi size={16} />}
                            onClick={() => setTokensFor(user)}
                          >
                            {t('tokens.title')}
                          </Menu.Item>
                        )}
                        {user.locked && (
                          <Menu.Item
                            leftSection={<IconLockOpen size={16} />}
                            onClick={() =>
                              unlock.mutate(user.id, {
                                onSuccess: () =>
                                  notifications.show({
                                    color: 'green',
                                    message: t('users.unlocked'),
                                  }),
                              })
                            }
                          >
                            {t('users.unlock')}
                          </Menu.Item>
                        )}
                        {user.is_active && user.id !== me?.id && (
                          <Menu.Item
                            leftSection={<IconEye size={16} />}
                            onClick={() => void viewAs(user)}
                          >
                            {t('viewAs.action')}
                          </Menu.Item>
                        )}
                      </Menu.Dropdown>
                    </Menu>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {users.data?.items.length === 0 && <Text c="dimmed">{t('users.empty')}</Text>}
      {totalPages > 1 && <Pagination total={totalPages} value={page} onChange={setPage} />}

      <CreateUserModal opened={createOpened} onClose={createModal.close} />
      <CreateServiceAccountModal opened={serviceOpened} onClose={serviceModal.close} />
      <UserTokensModal user={tokensFor} onClose={() => setTokensFor(null)} />
      <EditUserModal user={editing} onClose={() => setEditing(null)} />
      <SetPasswordModal user={passwordFor} onClose={() => setPasswordFor(null)} />
    </Stack>
  )
}
