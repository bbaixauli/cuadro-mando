import { Center, Loader } from '@mantine/core'
import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import { type Permission, useMe, usePermissions } from '../api/auth'

/**
 * Protege las rutas: sin sesión redirige al login (recordando la página) y, si el usuario debe
 * cambiar la contraseña, a esa pantalla. Con `permission` exige además ese permiso global.
 */
export function RequireAuth({
  children,
  permission,
  allowPendingPassword = false,
}: {
  children: ReactNode
  permission?: Permission
  allowPendingPassword?: boolean
}) {
  const me = useMe()
  const permissions = usePermissions()
  const location = useLocation()

  if (me.isPending) {
    return (
      <Center h="100vh">
        <Loader aria-label="Cargando" />
      </Center>
    )
  }
  if (!me.data) {
    const next = encodeURIComponent(location.pathname + location.search)
    return <Navigate to={`/login?next=${next}`} replace />
  }
  if (me.data.user.must_change_password && !allowPendingPassword) {
    return <Navigate to="/cambiar-password" replace />
  }
  if (permission && !(permissions ?? me.data.permissions).includes(permission)) {
    return <Navigate to="/" replace />
  }
  return children
}
