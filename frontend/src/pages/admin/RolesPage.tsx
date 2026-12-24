import { ActionIcon, Badge, Button, Group, Menu, Stack, Table, Text } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { IconDots, IconPencil, IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LdapTestButton } from './LdapTest'
import { type Role, useRoles } from '../../api/roles'
import { CreateRoleModal, DeleteRoleModal, EditRoleModal } from './RoleModals'
import { PageTitle } from '../../components/PageTitle'

export function RolesPage() {
  const { t } = useTranslation()
  const roles = useRoles()
  const [createOpened, createModal] = useDisclosure()
  const [editing, setEditing] = useState<Role | null>(null)
  const [deleting, setDeleting] = useState<Role | null>(null)

  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('roles.title')}</PageTitle>
        <Group gap="xs">
          <LdapTestButton />
          <Button leftSection={<IconPlus size={16} />} onClick={createModal.open}>
            {t('roles.create')}
          </Button>
        </Group>
      </Group>

      <Table.ScrollContainer minWidth={720}>
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('roles.name')}</Table.Th>
              <Table.Th>{t('roles.permissions')}</Table.Th>
              <Table.Th>{t('roles.users')}</Table.Th>
              <Table.Th aria-label={t('roles.actions')} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {roles.data?.map((role) => (
              <Table.Tr key={role.id}>
                <Table.Td>
                  <Text size="sm" fw={500}>
                    {role.name}
                  </Text>
                  {role.description && (
                    <Text size="xs" c="dimmed">
                      {role.description}
                    </Text>
                  )}
                  {role.ldap_groups.length > 0 && (
                    <Text size="xs" c="dimmed">
                      {t('roles.ldapGroupsList', { groups: role.ldap_groups.join(', ') })}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  {role.permissions.length ? (
                    <Group gap={4}>
                      {role.permissions.map((p) => (
                        <Badge key={p} variant="light">
                          {t(`permissions.${p}.label`)}
                        </Badge>
                      ))}
                    </Group>
                  ) : (
                    <Text size="sm" c="dimmed">
                      {t('roles.noPermissions')}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>{role.user_count}</Table.Td>
                <Table.Td>
                  <Menu position="bottom-end" withinPortal>
                    <Menu.Target>
                      <ActionIcon
                        variant="subtle"
                        aria-label={`${t('roles.actions')}: ${role.name}`}
                      >
                        <IconDots size={16} />
                      </ActionIcon>
                    </Menu.Target>
                    <Menu.Dropdown>
                      <Menu.Item
                        leftSection={<IconPencil size={16} />}
                        onClick={() => setEditing(role)}
                      >
                        {t('roles.edit')}
                      </Menu.Item>
                      <Menu.Item
                        color="red"
                        leftSection={<IconTrash size={16} />}
                        onClick={() => setDeleting(role)}
                      >
                        {t('roles.delete')}
                      </Menu.Item>
                    </Menu.Dropdown>
                  </Menu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {roles.data?.length === 0 && <Text c="dimmed">{t('roles.empty')}</Text>}

      <CreateRoleModal opened={createOpened} onClose={createModal.close} />
      <EditRoleModal role={editing} onClose={() => setEditing(null)} />
      <DeleteRoleModal role={deleting} onClose={() => setDeleting(null)} />
    </Stack>
  )
}
