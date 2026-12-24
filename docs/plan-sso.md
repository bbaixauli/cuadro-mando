# Plan: inicio de sesión único con OIDC (#41)

Análisis y plan de [#41](https://github.com/bbaixauli/cuadro-mando/issues/41). Este documento no
cambia nada de la aplicación. La issue pide autenticación federada además de LDAP: **OIDC con los
claims del proveedor asignados a roles**, probada con un proveedor simulado. Indicación del usuario
(24 de diciembre de 2026): **como alternativa a LDAP, configurable**.

**Progreso**: pendiente de decidir las preguntas del final.

## Estado actual

- **Acceso**: `POST /api/v1/auth/login` con usuario y contraseña (`auth/service.py`). Los usuarios
  locales se validan con su contraseña. El resto, contra LDAP si está activado (`auth/ldap.py`).
  - **Alta al primer acceso**: con `auto_create_users`, LDAP crea al usuario (`auth_source = ldap`).
  - **Grupo obligatorio**: con `required_group`, solo entra quien pertenece a ese grupo.
  - **Datos sincronizados en cada acceso**: nombre, correo, DN y atributos (para las reglas de
    fila).
  - **Roles**: los roles que tienen grupos LDAP asignados (`role_ldap_group`) se conceden o se
    quitan según la pertenencia a esos grupos. Los roles sin grupos no se tocan.
- **Sesión**: cookie `HttpOnly` con `SameSite=Lax` y cookie CSRF de doble envío. Caduca a las
  2 horas sin actividad y a las 12 horas en cualquier caso. Las cuentas de servicio no tienen
  sesión, solo tokens de API.
- **Configuración**: LDAP se edita en *Administración → Configuración* (#98), con la contraseña
  de la cuenta de servicio cifrada y la prueba paso a paso *Probar LDAP*. *Estado del sistema* y
  `cuadro-mando-diag` también lo comprueban.
- **URL pública**: solo existe `CM_MAIL__PUBLIC_URL`, para los enlaces de los correos.

## Diseño

### Origen de los usuarios del dominio: LDAP u OIDC

- **Un solo origen a la vez**, elegido en *Configuración*: *Ninguno*, *LDAP* u *OIDC*. Es un campo
  nuevo, `CM_AUTH__DIRECTORY` (`none`, `ldap` u `oidc`). Sustituye a `CM_LDAP__ENABLED`, que se
  sigue aceptando: si vale `true`, el origen es `ldap`.
- **Los usuarios locales** (y el administrador inicial) entran siempre con su contraseña, sea cual
  sea el origen. Así no se pierde el acceso si el proveedor cae o está mal configurado.
- **Cambiar de LDAP a OIDC**: los usuarios del dominio que ya existen se reconocen por el nombre de
  usuario y pasan a ser de OIDC en su primer acceso. Conservan sus roles asignados a mano, sus
  objetos y sus favoritos. Un usuario **local** nunca pasa a OIDC aunque coincida el nombre: se
  rechaza el acceso y se audita.

### Flujo (Authorization Code con PKCE)

1. La pantalla de acceso muestra el botón **«Entrar con …»** (texto configurable). Lleva a
   `GET /api/v1/auth/oidc/login?next=/cuadros/12`.
2. El backend guarda `state`, `nonce`, el `code_verifier` (PKCE S256) y `next` en una cookie
   temporal firmada (`HttpOnly`, `SameSite=Lax`, 10 minutos) y redirige al `authorization_endpoint`
   del proveedor.
3. El proveedor vuelve a `GET /api/v1/auth/oidc/callback`. El backend comprueba el `state`, canjea
   el código en el `token_endpoint` y valida el `id_token`: firma (JWKS), `iss`, `aud`, `exp`,
   `iat` y `nonce`. Si los grupos no vienen en el `id_token`, los pide al `userinfo_endpoint`.
4. Crea o actualiza el usuario, sincroniza los roles, abre la sesión con las mismas cookies que el
   acceso con contraseña y redirige a `next` (solo rutas relativas de la propia aplicación).
5. **Si algo falla**, vuelve a `/login?error=<código>` con un mensaje claro: proveedor no
   disponible, fuera del grupo obligatorio, usuario no dado de alta, usuario local con el mismo
   nombre o configuración incorrecta. El detalle técnico va al log y a la auditoría, no a la
   pantalla.

No se guardan los tokens del proveedor: solo sirven para identificar al usuario al entrar. La sesión
de la aplicación dura lo mismo que con contraseña.

### Usuarios, atributos y roles

- **Claims configurables**:
  - usuario: `preferred_username` por defecto (en Entra ID, `upn` o `email`);
  - nombre: `name`;
  - correo: `email`;
  - grupos: `groups`;
  - claims adicionales que se guardan como atributos del usuario, para las reglas de fila, igual que
    los atributos extra de LDAP.
- **Identidad estable**: se guarda el par `iss` + `sub` en el usuario (`external_dn`, que hoy
  guarda el DN de LDAP). Si cambia el nombre de usuario en el proveedor, se le reconoce por el
  `sub`.
- **Alta al primer acceso** (`auto_create_users`) y **grupo obligatorio** (`required_group`), igual
  que con LDAP.
- **Roles**: se reutiliza la asignación de grupos a roles (`role_ldap_group`), que pasa a llamarse
  en la interfaz **«Grupos del directorio»**. Valen para LDAP o para OIDC, según el origen. Los
  valores del claim de grupos se comparan sin distinguir mayúsculas. Pueden ser nombres o ids,
  como los GUID de Entra ID. La sincronización en cada acceso es la misma que la de LDAP.
- **Entra ID con más de 200 grupos**: el token no los trae (*overage*). Se avisa en el log y en
  *Probar OIDC*, y se recomienda limitar el claim a los grupos asignados a la aplicación. No se
  consulta Microsoft Graph.
- `auth_source = oidc` en la tabla de usuarios. *Usuarios* lo muestra, y no permite poner ni
  restablecer contraseña a estos usuarios.

### Cierre de sesión

- *Cerrar sesión* borra siempre la sesión de la aplicación.
- Con `logout_at_provider`, además redirige al `end_session_endpoint` del proveedor (con
  `id_token_hint` y vuelta a `/login`), para cerrar también la sesión del proveedor. Para eso hay
  que guardar el `id_token` en la sesión, cifrado. Pendiente de la pregunta 4.

### Configuración (`CM_OIDC__*`, editable en *Configuración*)

| Campo | Para qué |
| --- | --- |
| `issuer` | URL del emisor; el resto se lee de `/.well-known/openid-configuration` |
| `client_id`, `client_secret` | Cliente confidencial registrado en el proveedor; el secreto, cifrado |
| `scopes` | `openid profile email` y, si hace falta, el de grupos |
| `username_claim`, `display_name_claim`, `email_claim`, `groups_claim`, `extra_claims` | Ver [Usuarios, atributos y roles](#usuarios-atributos-y-roles) |
| `required_group`, `auto_create_users` | Como en LDAP |
| `button_label` | Texto del botón de la pantalla de acceso |
| `logout_at_provider` | Cerrar también la sesión del proveedor |
| `ca_pem`, `tls_verify`, `proxy`, `timeout_seconds` | Conexión con el proveedor, como en LLM |

- **URL pública**: la dirección de vuelta (`redirect_uri`) necesita la URL con la que los usuarios
  abren la aplicación. Propuesta: un campo general `CM_PUBLIC_URL`, que usan OIDC y los enlaces de
  los correos. `CM_MAIL__PUBLIC_URL` se sigue aceptando. *Configuración* muestra la
  `redirect_uri` exacta que hay que registrar en el proveedor.
- **Validación al guardar**: con origen OIDC, `issuer`, `client_id`, `client_secret` y la URL
  pública son obligatorios.

### Comprobaciones

- **Probar OIDC** en *Configuración*, con los valores del formulario, paso a paso como *Probar
  LDAP*:
  1. DNS, TCP y TLS del emisor;
  2. documento de descubrimiento (que el `issuer` coincida);
  3. JWKS;
  4. que el `token_endpoint` responda;
  5. las credenciales del cliente, si el proveedor permite `client_credentials` (si no, se omite
     el paso);
  6. la `redirect_uri` que hay que registrar.

  Los errores llevan código y pista en `errores-conocidos.md`.
- **Estado del sistema** y `cuadro-mando-diag`: el apartado de LDAP pasa a ser «Origen de los
  usuarios» y prueba el que esté elegido.
- **Auditoría**: `auth.login` con `source: oidc`. Los fallos quedan con su motivo:
  `oidc_state`, `oidc_token`, `oidc_required_group`, `oidc_local_user`…

### Seguridad

- **PKCE S256, `state` y `nonce`** de un solo uso. La cookie temporal va firmada y caduca a los
  10 minutos.
- **`next` solo admite rutas relativas** de la aplicación (`/…`, nunca `//` ni un esquema), para
  evitar redirecciones abiertas.
- **Validación del `id_token`**: solo algoritmos asimétricos (RS256/ES256/PS256), nunca `none` ni
  HS256 con el secreto. Las claves JWKS se guardan en caché y se vuelven a leer si llega un `kid`
  desconocido. Margen de reloj de 60 segundos.
- **Se rechazan** los accesos de cuentas de servicio y de usuarios locales por OIDC.
- **Librería**: [Authlib](https://authlib.org/) para validar el JWT y el JWKS (es la referencia en
  Python y solo depende de `cryptography`, que ya usamos). El flujo se hace con `httpx2`, como el
  resto de integraciones, para reutilizar proxy, CA y tiempo máximo.

## Pruebas

- **Backend**: un proveedor OIDC simulado en `tests/support` (descubrimiento, JWKS con claves
  generadas en la prueba, token y userinfo).
  - Casos:
    - acceso correcto con alta, sincronización de roles por grupos y atributos;
    - grupo obligatorio;
    - usuario local con el mismo nombre;
    - paso de un usuario LDAP a OIDC;
    - `state` o `nonce` incorrectos, `id_token` caducado, de otro emisor o audiencia, o mal
      firmado;
    - `next` con redirección abierta;
    - cierre de sesión en el proveedor.
  - Configuración: exclusión LDAP/OIDC y campos obligatorios.
  - *Probar OIDC* paso a paso.
- **Frontend**: botón en la pantalla de acceso según la configuración, mensajes de `?error=`,
  grupo OIDC en *Configuración* con *Probar OIDC* y la `redirect_uri`, etiqueta «Grupos del
  directorio» en *Roles*.
- **E2E**: un proveedor simulado en `compose.e2e.yaml`
  ([mock-oauth2-server](https://github.com/navikt/mock-oauth2-server), una imagen ligera con
  formulario de acceso y claims configurables). Se configura OIDC desde *Configuración*, se entra
  con el botón, se comprueba el rol concedido por grupo y se vuelve a la configuración inicial.
  Con axe y capturas para los manuales.

## Fases

1. **Backend**:
   - origen del directorio (`CM_AUTH__DIRECTORY`) y grupo `oidc` editable;
   - URL pública general;
   - flujo de acceso y de cierre de sesión;
   - usuarios, atributos y roles;
   - auditoría, *Probar OIDC*, estado y diagnóstico.

   Con pruebas contra el proveedor simulado. Manual de despliegue y referencia de configuración.
2. **Interfaz y E2E**: botón y errores en la pantalla de acceso, grupo OIDC en *Configuración*,
   «Grupos del directorio» en *Roles*, origen en *Usuarios*, E2E con mock-oauth2-server, manuales
   de usuario y de administración y capturas. Cierra #41.

## Preguntas

1. **SAML**: ¿basta con OIDC, o necesitáis SAML? ¿Qué proveedor usáis: Entra ID, ADFS, Keycloak u
   otro? Entra ID, ADFS 2016 o posterior y Keycloak ya ofrecen OIDC. SAML añade bastante
   complejidad (firmas XML y metadatos), así que propongo dejarlo fuera salvo que haga falta.
2. **Un origen o los dos**: ¿LDAP **u** OIDC, uno solo a la vez (la propuesta), o los dos a la vez
   durante una transición?
3. **Acceso local en la pantalla de acceso**: con OIDC, ¿el formulario de usuario y contraseña
   sigue visible bajo el botón, o se esconde tras un enlace «Entrar con un usuario local» para que
   no confunda a los usuarios del dominio?
4. **Cerrar sesión**: ¿también en el proveedor (sale de todas las aplicaciones corporativas), o
   solo en esta aplicación?
5. **Alta al primer acceso**: ¿activada por defecto, como en LDAP, o solo entran los usuarios que
   la administración haya dado de alta antes?
6. **URL pública general** (`CM_PUBLIC_URL`) para OIDC y los correos: ¿de acuerdo, o preferís un
   campo propio de OIDC?

## Decisiones

Pendientes.
