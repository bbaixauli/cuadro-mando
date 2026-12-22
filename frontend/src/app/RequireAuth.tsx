import { Center, Loader } from '@mantine/core'
import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import { useMe } from '../api/auth'

/**
 * Protege las rutas: sin sesión redirige al login (recordando la página) y, si el usuario debe
 * cambiar la contraseña, a esa pantalla. Con `superuser` exige además superusuario.
 */
export function RequireAuth({
  children,
  superuser = false,
  allowPendingPassword = false,
}: {
  children: ReactNode
  superuser?: boolean
  allowPendingPassword?: boolean
}) {
  const me = useMe()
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
  if (superuser && !me.data.user.is_superuser) {
    return <Navigate to="/" replace />
  }
  return children
}
