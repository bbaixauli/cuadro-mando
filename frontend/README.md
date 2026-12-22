# Frontend

Interfaz web en React 19 + TypeScript + Vite, con [Mantine](https://mantine.dev/) (componentes),
[TanStack Query](https://tanstack.com/query) (datos del servidor), React Router (rutas) e i18next
(textos, castellano por defecto).

```bash
npm ci
npm run dev           # http://localhost:5173 (hace de proxy de /api y /health a http://localhost:8000)
npm test              # Vitest + Testing Library
npm run lint          # oxlint
npm run format        # prettier
npm run typecheck     # tsc
npm run build         # build de producción
npm run api:generate  # regenera el cliente de la API (también: make api-client)
```

Para el backend en desarrollo: `cd ../backend && CM_ENVIRONMENT=development uv run cuadro-mando-api`.
Otra dirección de API: `VITE_API_TARGET=http://host:puerto npm run dev`.

## Estructura

```
src/
  main.tsx            arranque: proveedores + router
  app/                layout (AppShell), rutas, menú, tema, QueryClient, mensajes de error
  api/                cliente tipado (openapi-fetch), errores, hooks de consultas
    openapi.json      esquema exportado del backend   ┐ generados con
    schema.d.ts       tipos de rutas y modelos        ┘ npm run api:generate
  i18n/               textos (es.ts) y configuración de i18next
  pages/              páginas (una por ruta)
  components/         componentes reutilizables
  test/               configuración y utilidades de pruebas (renderApp, mockFetch)
```

## Convenciones

- **Llamadas a la API** siempre con el cliente `api` (`src/api/client.ts`). Está tipado con el OpenAPI
  del backend y convierte los errores en `ApiError` (código, mensaje, `requestId`) o `NetworkError`.
  Envuelve cada endpoint en un hook de TanStack Query en `src/api/queries.ts`.
- Tras cambiar la API del backend, ejecuta `make api-client` y haz commit de los ficheros generados.
  El CI falla si no están al día.
- **Errores**: las consultas y mutaciones que fallan muestran una notificación automáticamente, con la
  referencia de la petición. Usa `meta: { silent: true }` para gestionarlos a mano.
- **Textos** en `src/i18n/es.ts`, nunca literales en los componentes. Las claves están tipadas.
- **Menú**: añade las entradas en `src/app/nav.tsx` y las rutas en `src/app/routes.tsx`.
- **Sesión y permisos**: `useMe()` (`src/api/auth.ts`) es el usuario actual (`null` sin sesión) y
  `useCan()` dice si tiene un permiso global. Las rutas se protegen con `<RequireAuth>`, que redirige
  al login o al cambio de contraseña obligatorio (`permission` exige además ese permiso). Las
  entradas del menú se filtran por `permission` en `src/app/nav.tsx`. Ocultar algo en la interfaz
  no protege nada: el backend comprueba siempre los permisos. El cliente añade solo la cabecera CSRF, y un 401 en
  cualquier consulta lleva al login.
- **Pruebas**: `renderApp({ path })` monta la aplicación en memoria con todos los proveedores y
  `mockFetch({ '/ruta': () => jsonResponse(...) })` simula la API; `sessionHandlers(user, permisos)`
  simula la sesión. Usa localizadores accesibles (`getByRole`, `getByLabelText`).
