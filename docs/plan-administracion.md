# Plan: configuración desde la administración (#98)

Análisis y plan de [#98](https://github.com/bbaixauli/cuadro-mando/issues/98). Este documento no
cambia nada de la aplicación. La issue pide dos cosas:

1. Pasar a la administración de la aplicación las variables de entorno que se pueda.
2. Probablemente, un permiso nuevo para gestionar esa configuración.

**Progreso**: hecho. Parte 1 (configuración en el servidor), parte 2 (LDAP y LLM, con secretos
cifrados, pruebas con valores sin guardar y modelos del servidor) y parte 3 (pantalla
*Administración → Configuración*).

## Estado actual

- **Toda la configuración son variables `CM_*`**: unas 115 en 14 grupos, documentadas en la
  [referencia de configuración](configuracion.md), que se genera desde `config.py`. Cambiar
  cualquiera obliga a editar el `.env` y reiniciar los servicios (API, worker y planificador).
- **Cómo se leen**: `get_settings()` construye un `Settings` una vez por proceso (`lru_cache`). La
  API lo guarda en `app.state.settings` y lo inyecta con `SettingsDep`. El worker lo recibe al
  arrancar. El autenticador LDAP (`app.state.ldap`) también se construye al arrancar.
- **Configuración en BBDD**: la tabla `app_config` (nombre → JSON) ya existe y la usa la apariencia
  (#96), con su permiso propio y su auditoría.
- **Secretos en BBDD**: las credenciales de las conexiones se guardan cifradas con la clave maestra
  (`SecretBox`) y `cuadro-mando-db rotate-secrets` las vuelve a cifrar al rotarla.
- **Pruebas en vivo**: *Probar LDAP* y *Probar LLM* ya revisan la configuración paso a paso, pero
  solo la del entorno.

## Qué pasa a la administración

El criterio:

- **Pasan** las **políticas y los límites funcionales**: lo que decide quien administra la aplicación
  y puede cambiar sin reiniciar.
- **Se quedan** en el entorno:
  - lo que hace falta **para arrancar** (BBDD interna, Redis, clave maestra, almacenamiento);
  - lo que depende **de la infraestructura** (puertos, procesos, memoria, HTTPS);
  - lo que **solo lee un proceso al arrancar**.

### Pasan (79)

| Grupo | Variables | Notas |
| --- | --- | --- |
| Autenticación | `SESSION_IDLE_MINUTES`, `SESSION_MAX_HOURS`, `PASSWORD_MIN_LENGTH`, `PASSWORD_MIN_CLASSES`, `MAX_FAILED_LOGINS`, `LOCKOUT_MINUTES`, `API_TOKEN_MAX_DAYS` | Las sesiones abiertas usan la nueva duración desde su siguiente petición |
| LDAP | Todas: activación, URLs, TLS, modo de bind, cuenta de servicio, búsquedas, atributos, grupos, grupo requerido, alta automática | La contraseña de la cuenta de servicio se guarda cifrada. La CA pasa de ruta a PEM pegado, como en las fuentes REST |
| LLM | Todas: activación, URL, clave, modelos, tiempos, tokens, temperatura, proxy, TLS, política de datos y sus límites | La clave se guarda cifrada. La CA, como PEM pegado |
| Conexiones | Tiempos de prueba, conexión, consulta y vista previa; filas máximas; filas de la vista previa; consultas simultáneas por conexión; espera por conexión libre; caché de esquemas | Son los valores por defecto: cada conexión puede seguir fijando los suyos. El pool nuevo se aplica a las conexiones que se abran después |
| Datos y descargas | Snapshots que se conservan, retención diaria, semanal y mensual, filas por consulta, filas por exportación, umbral de exportación en segundo plano, horas que se guardan las exportaciones | |
| Tablas internas | Filas por tabla, tamaño de importación | El tamaño máximo de petición del proxy (`client_max_body_size`) sigue limitando por encima |
| Planificador | Zona horaria, reintentos, esperas entre reintentos y con la conexión ocupada | |
| Auditoría | Retención, cuándo se purga, registrar llamadas con token, eventos por exportación, días del dataset de uso y cuándo se regenera | |

### Se quedan en el entorno

| Grupo | Por qué |
| --- | --- |
| General (`ENVIRONMENT`, `LOG_*`) | Se leen antes de conectar con la BBDD; el modo producción cambia la seguridad de la API |
| BBDD interna y Redis | Hacen falta para leer la configuración |
| API (host, puerto, subruta, procesos) | Los usa uvicorn al arrancar |
| Secretos (clave maestra) | Es la que cifra lo que se guarda en la BBDD |
| Almacenamiento de los datasets | Infraestructura; cambiarlo en caliente dejaría los datasets en otro sitio |
| `AUTH__COOKIE_SECURE`, `AUTH__INITIAL_ADMIN_*` | Dependen de si hay HTTPS; el administrador inicial se crea antes de que haya nadie |
| DuckDB (memoria, hilos), grupo Parquet, lote de lectura, tiempo de inactividad del pool | Recursos de la máquina; se dimensionan con ella |
| Worker: hilos, cola, sincronización, cerrojo | Los lee cada proceso al arrancar; la cola identifica la instalación |
| Variables de las imágenes y de compose | Son de despliegue |

## Diseño

### Prioridad entre la administración y el entorno

**Manda la administración.** El entorno solo da el valor inicial:

1. **Primer arranque** con esta versión (también en una instalación nueva): se copian a la BBDD los
   valores editables que estén definidos en el entorno. Lo hace la orden de migración
   (`cuadro-mando-db upgrade`, la del servicio `migrate` o `CM_MIGRATE_ON_START`), una sola vez por
   grupo: si ya existe la fila `settings.<grupo>` no se toca. En la auditoría queda
   `settings.seed` con las variables copiadas.
2. **Después**, cada valor sale de la administración o, si no se ha fijado nunca, del valor por
   defecto. Las variables editables que sigan en el `.env` **se ignoran**.
3. Para que eso no pase sin avisar, si una variable editable sigue definida en el entorno con un
   valor distinto del efectivo:
   - se registra un aviso al arrancar;
   - aparece en *Estado del sistema* y en `diag` («`CM_LDAP__URLS` está en el entorno pero manda la
     administración»);
   - el campo lo indica en la pantalla.

   El manual de despliegue explica que, tras el primer arranque, se pueden quitar del `.env`.

Una instalación que ya existe no cambia de comportamiento al actualizar: lo que tenía en el `.env`
pasa a la BBDD con el mismo valor.

### Guardado

- Una fila de `app_config` por grupo (`settings.auth`, `settings.ldap`…) con **solo los valores
  cambiados**. No hace falta migración.
- Se valida con los mismos modelos de `config.py`: tipos, rangos y reglas entre campos (por
  ejemplo, LDAP en modo *search* exige cuenta de servicio). La validación se hace con el grupo
  completo (lo guardado más los valores por defecto), así que no se guarda nunca una combinación inválida.
- **Secretos** (contraseña de la cuenta LDAP y clave del LLM): cifrados con `SecretBox`, de solo
  escritura. La API devuelve si están puestos, nunca el valor.
  `rotate-secrets` los incluye.
- Cada cambio queda en la auditoría (`settings.update`, `settings.reset`) con el grupo, los campos
  y los valores anterior y nuevo. Los secretos aparecen como «cambiado».

### Aplicación sin reiniciar

- Un proveedor `effective_settings()` sustituye a `get_settings()` en los puntos que usan valores
  editables. Combina el `Settings` del entorno con las filas `settings.*` y guarda el resultado en
  una caché por proceso de 10 s.
- El proceso que guarda se actualiza al momento; los demás procesos de la API, el worker y el
  planificador, en 10 s como mucho. Basta una consulta pequeña a `app_config` cada 10 s por
  proceso. No hace falta Redis.
- Lo que hoy se construye al arrancar se reconstruye al cambiar su grupo: el autenticador LDAP, el
  cliente del LLM y las planificaciones de la purga y del dataset de uso (el planificador ya relee
  sus trabajos cada `SYNC_SECONDS`).

### Pantalla

*Administración → Configuración*, con una pestaña por grupo. Cada campo muestra:

- su valor, su ayuda (la misma de la referencia) y el valor por defecto;
- de dónde sale: *por defecto* o *administración*, y el aviso si la variable sigue en el entorno
  con otro valor;
- *Restablecer* para volver al valor por defecto.

Las pestañas de LDAP y LLM tienen **Probar con estos valores**: las comprobaciones de *Probar LDAP*
y *Probar LLM* con lo que hay en el formulario, antes de guardar. Así un error en la URL o en la
cuenta de servicio no deja a nadie sin entrar. Comprueban **todo lo que se pueda** sin iniciar
sesión. A lo que ya hacen se añade:

| Prueba | Ya comprueba | Se añade |
| --- | --- | --- |
| LDAP | Configuración; DNS, TCP, TLS y servidor de cada URL; cuenta de servicio; bases de usuarios y grupos; con un usuario, su DN, contraseña, grupos y grupo requerido | Caducidad y nombre del certificado de cada servidor; que el filtro de usuarios es válido y encuentra usuarios; que el filtro de grupos encuentra grupos; que el grupo requerido existe (también sin usuario); que existen los grupos asociados a roles; que los atributos de nombre, correo y extra están en las entradas; con un usuario, los valores de esos atributos y los roles que recibiría |
| LLM | Configuración, ruta (proxy), DNS, TCP, TLS, API y que existen los modelos | Caducidad y nombre del certificado; que la clave es válida y a qué modelos da acceso; para cada modelo configurado, una respuesta corta con su tiempo y tokens; que `MAX_TOKENS` y el contexto del análisis caben en el modelo, si el servidor publica sus límites (LiteLLM `/model/info`) |

**Modelos del LLM con selector**: en cuanto hay URL (y clave, si hace falta), la pantalla pide al
servidor la lista de modelos (`/v1/models`, el estándar de OpenAI que sigue LiteLLM; con
`/model/info`, también sus límites) y los cuatro campos de modelo pasan a ser un selector con
búsqueda. La petición la hace el backend con los valores del formulario, así la clave no llega al
navegador. Si el servidor no da la lista, el campo sigue siendo de texto libre, con el motivo.

**Para no quedarse fuera**: no se puede guardar LDAP con un *grupo requerido* del que no sea
miembro quien está guardando, si es un usuario del directorio. Los usuarios locales siguen entrando
siempre aunque el LDAP falle.

### Diagnóstico y documentación

- *Estado del sistema* y `diag` usan la configuración efectiva e indican de dónde sale cada valor.
- La referencia de configuración generada añade una columna **Administración** (sí o no).
- Manual de administración: sección «Configuración». Manual de despliegue: cuándo conviene fijar
  algo en el entorno.

## Fases

Tres PR, cada una con sus pruebas y su documentación:

1. **Configuración efectiva en el servidor**:
   - proveedor con caché, prioridad administración → defecto;
   - copia inicial desde el entorno en la migración y aviso de las variables que se ignoran;
   - API `GET/PUT/DELETE /api/v1/settings/{grupo}` con el origen de cada valor;
   - secretos cifrados y en `rotate-secrets`;
   - permiso y auditoría;
   - los grupos sin dependencias al arrancar: autenticación, conexiones, datos, tablas, planificador
     y auditoría;
   - pruebas de integración en PostgreSQL y Oracle, incluida la propagación entre procesos.
2. **LDAP y LLM**:
   - reconstrucción del autenticador y del cliente;
   - CA como PEM;
   - *Probar con estos valores* en la API, con las comprobaciones nuevas;
   - lista de modelos del servidor LLM;
   - la protección contra quedarse fuera;
   - E2E con el OpenLDAP y el LLM falso del stack de pruebas.
3. **Pantalla** *Administración → Configuración*:
   - pestañas, origen de cada valor, restablecer, probar;
   - selector de modelos del LLM;
   - axe en claro y oscuro;
   - captura;
   - manuales y referencia generada. Cierra #98.

## Decisiones

Aprobadas el 24/12/2026:

1. **Permiso**: uno nuevo, `settings.manage` («Configurar la aplicación»), aparte de *Gestionar
   conexiones*. Su ayuda advierte que permite cambiar el LDAP y la política de contraseñas.
2. **Prioridad**: manda la administración; el entorno solo da el valor inicial.
3. **Alcance**: las listas de arriba. Además, las pruebas de LDAP y LLM comprueban todo lo que
   puedan, y los modelos del LLM se eligen de la lista que da su servidor.
4. **Instalaciones existentes**: la primera vez se copian a la BBDD los valores del `.env`.
