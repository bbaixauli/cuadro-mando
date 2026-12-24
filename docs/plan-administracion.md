# Plan: configuración desde la administración (#98)

Análisis y plan de [#98](https://github.com/bbaixauli/cuadro-mando/issues/98). Este documento no
cambia nada de la aplicación. La issue pide dos cosas:

1. Pasar a la administración de la aplicación las variables de entorno que se pueda.
2. Probablemente, un permiso nuevo para gestionar esa configuración.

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

### Prioridad entre entorno y administración

Cada valor sale de, por orden:

1. **El entorno**, si la variable está definida. En la pantalla aparece **fijado por el entorno**, en
   solo lectura, con el nombre de la variable.
2. **La administración**, si se ha cambiado allí.
3. **El valor por defecto**.

Así quien despliega puede seguir forzando valores (por ejemplo, la política de contraseñas o la
URL del LDAP), y nadie cambia en la pantalla algo que el `.env` pisaría. Una instalación que ya
existe no cambia nada al actualizar: lo que tiene en el `.env` sigue mandando. Para gestionarlo
desde la pantalla basta con quitar la variable.

### Guardado

- Una fila de `app_config` por grupo (`settings.auth`, `settings.ldap`…) con **solo los valores
  cambiados**. No hace falta migración.
- Se valida con los mismos modelos de `config.py`: tipos, rangos y reglas entre campos (por
  ejemplo, LDAP en modo *search* exige cuenta de servicio). La validación se hace con el entorno y
  los valores por defecto ya combinados, así que no se guarda nunca una combinación inválida.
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
- de dónde sale: *por defecto*, *administración* o *entorno* (este último en solo lectura, con la
  variable);
- *Restablecer* para volver al valor por defecto.

Las pestañas de LDAP y LLM tienen **Probar con estos valores**: las comprobaciones de *Probar LDAP*
y *Probar LLM* con lo que hay en el formulario, antes de guardar. Así un error en la URL o en la
cuenta de servicio no deja a nadie sin entrar.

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
   - proveedor con caché, prioridad entorno → administración → defecto;
   - API `GET/PUT/DELETE /api/v1/settings/{grupo}` con el origen de cada valor;
   - secretos cifrados y en `rotate-secrets`;
   - permiso y auditoría;
   - los grupos sin dependencias al arrancar: autenticación, conexiones, datos, tablas, planificador
     y auditoría;
   - pruebas de integración en PostgreSQL y Oracle, incluida la propagación entre procesos.
2. **LDAP y LLM**:
   - reconstrucción del autenticador y del cliente;
   - CA como PEM;
   - *Probar con estos valores* en la API;
   - la protección contra quedarse fuera;
   - E2E con el OpenLDAP y el LLM falso del stack de pruebas.
3. **Pantalla** *Administración → Configuración*:
   - pestañas, origen de cada valor, restablecer, probar;
   - axe en claro y oscuro;
   - captura;
   - manuales y referencia generada. Cierra #98.

## Decisiones pendientes

1. **Permiso**: propongo uno nuevo, `settings.manage` («Configurar la aplicación»), aparte de
   *Gestionar conexiones*. Quien lo tiene puede cambiar el LDAP o la política de contraseñas, que
   es casi tanto como ser superusuario, así que lo dejaría claro en su ayuda. La alternativa es
   reservar LDAP y LLM a los superusuarios y dar el permiso solo para lo demás.
2. **Prioridad**: propongo que **el entorno mande** y bloquee el campo en la pantalla. La
   alternativa es que el entorno sea solo el valor inicial y la administración lo pise. Es más
   cómodo, pero un cambio en el `.env` dejaría de tener efecto sin avisar.
3. **Alcance**: ¿están bien las listas de arriba? En particular, LDAP y LLM completos en la
   administración (lo más útil, pero lo más delicado), y DuckDB y los hilos del worker en el
   entorno.
4. **Valores en el `.env` de instalaciones existentes**: propongo no migrarlos (siguen mandando) y
   que la pantalla los muestre como fijados por el entorno. La alternativa es una orden que los
   copie a la BBDD para poder quitarlos del `.env`.
