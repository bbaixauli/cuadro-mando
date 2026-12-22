export const es = {
  app: {
    title: 'Cuadro de mando',
    subtitle: 'Cuadros de mando y explotación de información',
  },
  nav: {
    home: 'Inicio',
    toggle: 'Mostrar u ocultar el menú',
  },
  home: {
    title: 'Inicio',
    welcome: 'Bienvenido a la aplicación de cuadros de mando.',
    version: 'Versión {{version}} · entorno {{environment}}',
    status: 'Estado del sistema',
    checks: {
      database: 'BBDD interna',
      redis: 'Redis',
    },
    ok: 'Disponible',
    error: 'No disponible',
  },
  errors: {
    title: 'Se ha producido un error',
    network: 'No se puede conectar con el servidor. Comprueba la conexión.',
    unexpected: 'Error inesperado.',
    requestId: 'Referencia: {{requestId}}',
    notFoundTitle: 'Página no encontrada',
    notFoundText: 'La página que buscas no existe o se ha movido.',
    backHome: 'Volver al inicio',
    retry: 'Reintentar',
  },
} as const
