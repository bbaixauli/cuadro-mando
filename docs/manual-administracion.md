# Manual de administración

Para quien gestiona la aplicación desde dentro: usuarios, roles y permisos, conexiones a las
fuentes de datos, seguridad de los datos, ejecuciones, tokens, auditoría, apariencia y
configuración. La instalación y la
configuración del servidor están en el [manual de despliegue](manual-despliegue.md) y en la
[referencia de configuración](configuracion.md).

Las opciones de administración aparecen en el menú lateral, en *Administración*, según los permisos
de cada uno: *Usuarios*, *Roles*, *Conexiones*, *Auditoría*, *Estado del sistema*,
*Apariencia* y *Configuración*.

## Primeros pasos

1. Entra con `admin` y la contraseña inicial; la aplicación pide cambiarla.
2. **Conexiones**: da de alta un servidor, una credencial y una conexión, y pruébala (ver
   [Conexiones](#conexiones-a-las-fuentes-de-datos)).
3. **Roles**: crea los roles con sus permisos globales (p. ej. «Analistas» con *Crear consultas* y
   *Crear cuadros de mando*, y «Lectores» sin permisos globales). Con LDAP, asócialos a grupos del
   directorio.
4. **Usuarios**: da de alta los locales y asígnales roles. Los del directorio entran directamente si
   LDAP está configurado.
5. Comparte las consultas y los cuadros con los roles que deban verlos (*Compartir* en cada uno).
6. Revisa *Estado del sistema*: todo debe estar en verde o con avisos entendidos.

## Usuarios

*Administración → Usuarios* (permiso *Gestionar usuarios*). Cada usuario tiene un **origen**:

![Usuarios](img/usuarios.png)

| Origen | Cómo entra | Contraseña |
| --- | --- | --- |
| **Local** | Usuario y contraseña de la aplicación | La pone un administrador (*Contraseña inicial*) y el usuario debe cambiarla al entrar |
| **LDAP** | Usuario y contraseña del directorio | La del directorio; la aplicación nunca la guarda |
| **Cuenta de servicio** | No inicia sesión: solo usa [tokens de API](#tokens-de-api-y-cuentas-de-servicio) | Ninguna |

- **Bloqueo**: tras `CM_AUTH__MAX_FAILED_LOGINS` intentos fallidos (5) la cuenta se bloquea
  `CM_AUTH__LOCKOUT_MINUTES` (15). *Desbloquear* la libera antes.
- **Establecer contraseña** (usuarios locales): cierra sus sesiones y le obliga a cambiarla al
  entrar.
- **Desactivar** un usuario le impide entrar y anula sus tokens, pero conserva lo que ha creado y su
  rastro en la auditoría.
- **Atributos**: datos adicionales del usuario (`nombre=valor1, valor2`, uno por línea), usados por
  las [reglas de fila](#seguridad-de-fila). En los usuarios LDAP vienen del directorio
  (`CM_LDAP__EXTRA_ATTRIBUTES`) y no se editan.
- **Superusuario**: tiene todos los permisos y no está sujeto a la seguridad de los datos. Solo otro
  superusuario puede crearlo o modificarlo.
- Las contraseñas locales deben tener al menos `CM_AUTH__PASSWORD_MIN_LENGTH` caracteres (12) y
  `CM_AUTH__PASSWORD_MIN_CLASSES` tipos de carácter (3 de: minúsculas, mayúsculas, dígitos, otros).

### Ver como otro usuario

*Usuarios → Ver como este usuario* muestra la aplicación con los permisos, roles y seguridad de datos
de ese usuario: sirve para comprobar qué ve sin pedirle la contraseña.

- Es de **solo lectura**: no se puede modificar nada ni descargar.
- Una barra fija avisa de que se está viendo como otro usuario y permite salir.
- Queda en la auditoría (`security.view_as`). Solo un superusuario puede ver como otro superusuario.

## Roles y permisos

Los permisos se dan a **roles** y los roles a usuarios. Hay dos clases de permisos.

**Globales** (*Administración → Roles*, permiso *Gestionar roles*):

![Roles](img/roles.png)

| Permiso | Permite |
| --- | --- |
| Gestionar usuarios | Crear y modificar usuarios, asignarles roles y *ver como* |
| Gestionar roles | Crear y modificar roles y sus permisos |
| Gestionar conexiones | Servidores, credenciales, conexiones y destinos de los envíos; *Estado del sistema*; probar el LLM |
| Crear consultas | Definir consultas nuevas sobre las conexiones activas |
| Crear cuadros de mando | Diseñar cuadros de mando nuevos |
| Gestionar tablas internas | Crear tablas internas y modificar su estructura |
| Ver auditoría | Consultar la auditoría y el cuadro de uso |
| Configurar la apariencia | Colores, logos, tipografía, pie y aviso de la pantalla de acceso |
| Configurar la aplicación | Políticas de contraseñas y sesiones, LDAP, LLM, correo, límites, retenciones, planificador y auditoría, sin reiniciar. En la práctica es casi como ser superusuario: dalo solo a quien administra la aplicación |
| Programar envíos | Enviar por correo o a una carpeta de red el resultado de las consultas planificadas que puede editar (ver [Envíos de resultados](#envíos-de-resultados)). Saca datos de la aplicación: dalo a pocos |
| Ver el estado del sistema en el inicio | Una línea en la página de inicio con el estado de la BBDD interna, Redis, workers y planificador (ver [Página de inicio](#página-de-inicio)). El detalle, en *Estado del sistema*, sigue pidiendo *Gestionar conexiones* |

**Sobre cada objeto** (consultas, datasets, tablas internas y cuadros de mando), desde el diálogo
*Compartir* del propio objeto:

| Permiso | Permite |
| --- | --- |
| Ver | Verlo y consultar sus datos (con la seguridad de los datos) |
| Ejecutar | Lanzar una consulta contra la fuente, si admite ejecución bajo demanda |
| Descargar | Descargar sus datos (CSV, Excel, JSON) y usarlo con tokens de API |
| Editar | Modificarlo y compartirlo; incluye todos los anteriores |

- Quien crea un objeto es su **propietario** y tiene todos los permisos sobre él.
- **Nadie concede lo que no tiene**: un administrador que no es superusuario solo puede dar a un rol
  permisos globales que él tiene, asignar roles cuyos permisos tiene todos y compartir un objeto con
  permisos que él tiene sobre ese objeto.
- En la ficha de cada rol, *Permisos sobre objetos* lista lo que se le ha compartido y permite
  quitarlo.
- Borrar un rol se lo quita a sus usuarios y elimina sus permisos sobre objetos.

## Usuarios del directorio (LDAP)

Con LDAP activado (`CM_LDAP__*`, ver la [referencia](configuracion.md#ldap--active-directory)),
quien no existe como usuario local se valida contra el directorio. Los usuarios locales se validan
siempre en local, así que `admin` sigue entrando aunque el directorio no responda.

- **Alta automática**: en el primer acceso se crea el usuario, salvo con
  `CM_LDAP__AUTO_CREATE_USERS=false`; entonces hay que darlo de alta antes (con origen LDAP).
- **Datos**: nombre, correo y atributos se copian del directorio en cada acceso.
- **Roles por grupos**: en *Roles*, el campo *Grupos LDAP* admite el DN o el nombre de uno o varios
  grupos (sin distinguir mayúsculas; incluye grupos anidados). En cada acceso, los roles con grupos
  se conceden o se quitan según la pertenencia. Los roles sin grupos se asignan a mano y no se
  tocan.
- **Grupo requerido**: con `CM_LDAP__REQUIRED_GROUP` solo entran sus miembros.

### Probar LDAP

*Usuarios* o *Roles* → **Probar LDAP** revisa por pasos la configuración, cada servidor (DNS,
puerto, TLS, rootDSE), la cuenta de servicio, las bases de búsqueda, que el filtro de usuarios
encuentra usuarios con nombre y correo, que el filtro de grupos encuentra grupos y que existen los
grupos asignados a roles y el grupo requerido. Con un nombre de usuario, además:

- busca su DN (si el filtro no lo encuentra, prueba otros atributos y dice con cuál aparece);
- comprueba la contraseña, si se indica (con el motivo exacto de Active Directory: contraseña
  caducada, cuenta deshabilitada, bloqueada…);
- muestra sus grupos y los roles que recibiría.

No inicia sesión, no crea el usuario ni guarda la contraseña. Queda auditado (`ldap.test`).

### Un usuario del dominio no puede entrar

1. *Probar LDAP* con su usuario y contraseña: el paso que falla dice la causa y qué revisar.
2. *Auditoría*, acción *Inicio de sesión* con resultado fallido: cada intento guarda el motivo.
3. En los logs de la API (`docker compose logs api`):

| Evento | Causa probable |
| --- | --- |
| `ldap_servidor_no_disponible`, `ldap_no_disponible` | Red, puerto o certificado: la CA interna va en `deploy/certs/` (montada en `/certs`) o en `CM_LDAP__CA_FILE` |
| `ldap_cuenta_de_servicio_rechazada` | `CM_LDAP__BIND_DN` o `CM_LDAP__BIND_PASSWORD` |
| `ldap_usuario_no_encontrado` | La búsqueda no devuelve al usuario: revisa la base y el filtro del evento. En AD, `(sAMAccountName={username})`, y el usuario se escribe sin `DOMINIO\` |
| `ldap_credenciales_invalidas` | Contraseña incorrecta, o cuenta deshabilitada o caducada en el directorio |
| `ldap_fuera_del_grupo_requerido` | No pertenece a `CM_LDAP__REQUIRED_GROUP` |
| `ldap_usuario_no_dado_de_alta` | `CM_LDAP__AUTO_CREATE_USERS=false` y el usuario no existe en la aplicación |

Si no aparece ningún evento LDAP, la configuración no llega al contenedor: `docker compose exec api
env` debe mostrar las `CM_LDAP__*`.

## Conexiones a las fuentes de datos

*Administración → Conexiones* (permiso *Gestionar conexiones*) tiene cuatro pestañas:

- **Servidores**: motor, host, puerto, base de datos o servicio, y TLS. También los servicios REST
  (ver [Fuentes REST](#fuentes-rest)).
- **Credenciales**: usuario y contraseña, que se guarda cifrada y no se vuelve a mostrar. Una misma
  credencial puede servir para varios servidores y para los destinos de los envíos. Para los
  destinos SFTP también puede ser de tipo **Clave SSH**: usuario, clave privada (OpenSSH, PEM o
  PKCS#8; RSA, ECDSA o Ed25519) y, si la tiene, su frase de paso. La clave se comprueba al
  guardarla, se cifra como las contraseñas y no se vuelve a mostrar; las conexiones no la admiten.
- **Conexiones**: un servidor y una credencial, con un esquema por defecto opcional y sus límites.
  Solo las conexiones **activas** se pueden usar en consultas.
- **Destinos**: a dónde se pueden enviar los resultados de las consultas planificadas (ver
  [Destinos de los envíos](#destinos-de-los-envíos)).

No se puede borrar un servidor ni una credencial que use alguna conexión o destino.

![Conexiones](img/conexiones.png)

**Usa un usuario de solo lectura** en la fuente. La aplicación ya abre las sesiones en modo de
solo lectura en PostgreSQL y MySQL, y solo admite sentencias `SELECT`/`WITH`, pero en Oracle no
hay sesiones de solo lectura: sus permisos son la única garantía.

### Por motor

**PostgreSQL**: host, puerto (5432) y base de datos.

**Oracle**:

- **Conectar por** *Nombre de servicio* (por defecto; el `SERVICE_NAME` del `tnsnames.ora`, p. ej.
  `ORCLPDB1`) o *SID* (el `SID=` del `tnsnames.ora`, p. ej. `ORCL`). Si el listener responde
  `DPY-6001: Service … is not registered`, el valor es un SID: cambia *Conectar por*.
- El driver es `python-oracledb` en modo *thin* (no necesita Oracle Instant Client). Requiere Oracle
  ≥ 12.1 y **no admite** el cifrado nativo de Oracle (Native Network Encryption) ni los verificadores
  de contraseña antiguos (10G). Si el servidor exige cifrado, usa TLS (TCPS).
- **TLS (TCPS)**: con un modo TLS se conecta por TCPS al puerto indicado (normalmente 2484, no
  1521). Con *TLS verificando el certificado* se comprueba además que el nombre del certificado
  coincide con el servidor.

**MySQL / MariaDB**: host, puerto (3306) y base de datos.

### Fuentes REST

Un servicio web que devuelve JSON, CSV o Excel (un portal de datos abiertos, la API de otra
aplicación…) se da de alta como un servidor con el motor **Servicio REST**. Sus consultas tienen
lo mismo que las de una base de datos: parámetros, planificación, versiones, seguridad de fila,
cuadros de mando y descargas.

- **URL base** (`http://` o `https://`): las rutas de las consultas son relativas a ella. Con https
  se verifica el certificado: pega la CA propia en *CA (PEM)* o elige *TLS sin verificar* solo para
  pruebas. No pongas usuario ni contraseña en la URL.
- **Autenticación**, con el secreto siempre en la **credencial de la conexión**:

  | Tipo | Usuario de la credencial | Contraseña de la credencial |
  | --- | --- | --- |
  | Ninguna | (no hace falta credencial) | |
  | Básica | Usuario | Contraseña |
  | Token (Bearer) | Un nombre descriptivo | El token |
  | Clave de API | Un nombre descriptivo | La clave (en la cabecera o el parámetro indicado) |
  | OAuth2 (client credentials) | client_id | client_secret (con la URL del token y el scope) |

- **Cabeceras fijas**: una por línea, `Nombre: valor`, para todas las peticiones.
- **Proxy**: el de esta fuente. Vacío, se usa el de la instalación (`HTTPS_PROXY`/`NO_PROXY`).
- **Ruta de prueba**: la que se pide al probar el servidor y la conexión. Debe ser una ruta
  ligera, p. ej. `ventas?page=1&size=1`.

*Probar servidor* no usa la credencial: si la fuente pide autenticación, el resultado es un aviso
(«responde y pide credenciales»), no un error. *Probar conexión* pide antes el token, si es OAuth2,
y después la ruta de prueba con las credenciales. Cómo se escribe una consulta REST está en el
[manual de usuario](manual-usuario.md#consultas-sobre-fuentes-rest). Por seguridad, la aplicación
solo sigue enlaces de paginación al mismo servidor de la URL base, así las credenciales no se
mandan a otro sitio.

### TLS y CA

| Modo | Qué hace |
| --- | --- |
| Sin TLS | Tráfico sin cifrar |
| TLS verificando el certificado | Cifra y comprueba la CA y el nombre del servidor. La CA propia se pega en *CA (PEM)*; vacío, las del sistema (que incluyen las montadas en `/certs`) |
| TLS sin verificar (inseguro) | Cifra sin comprobar la identidad del servidor. Solo para pruebas: se marca como inseguro y queda auditado |

### Probar servidor y conexión

- **Probar servidor** (sin credencial) comprueba por pasos que el host se resuelve, que el puerto
  responde, que quien responde es **el motor elegido** y el TLS (CA, caducidad, nombre). En Oracle
  comprueba además el servicio o el SID; para ello intenta entrar con el usuario inexistente
  `cm_diagnostico`, que puede aparecer en la auditoría de la BBDD de origen.
- **Probar conexión** añade el usuario y la contraseña, el esquema por defecto y la lectura del
  catálogo (tablas visibles).

![Resultado de «Probar conexión»](img/probar-conexion.png)

Cada paso que falla trae la causa probable y qué revisar. Recuerda que `localhost` es el propio
contenedor de la aplicación, no el servidor anfitrión.

Errores frecuentes:

| Error | Causa |
| --- | --- |
| `ORA-12514`, `DPY-6001` | El servicio no existe en ese listener: revisa el nombre o prueba con SID |
| `ORA-12505`, `DPY-6003` | El SID no existe: revisa el valor o prueba con nombre de servicio |
| `ORA-01017` | Usuario o contraseña incorrectos |
| `ORA-28000` / `ORA-28001` | Cuenta bloqueada / contraseña caducada en Oracle |
| `ORA-12541`, `DPY-6005` | Nada escucha en ese host y puerto (listener parado, puerto equivocado o cortafuegos) |
| `DPY-3001` | El servidor exige cifrado nativo de Oracle: usa TCPS |
| `DPY-3015` | Verificador de contraseña 10G: hay que regenerar la contraseña en Oracle |
| `no pg_hba.conf entry` | PostgreSQL no admite conexiones desde la IP de la aplicación |
| MySQL `1045` / `1130` | Credenciales incorrectas / el host de la aplicación no tiene acceso |

La lista completa, con qué revisar en cada caso, está en [errores conocidos](errores-conocidos.md).

### Límites

Protegen la fuente. Cada conexión puede fijar los suyos; vacíos, se usan los de la instalación
(`CM_CONNECTIONS__*`):

| Límite | Por defecto | Efecto |
| --- | --- | --- |
| Consultas simultáneas | 4 | Ejecuciones a la vez contra esa conexión, entre todos los workers; el resto espera su turno |
| Tiempo máximo (s) | 600 | Pasado ese tiempo la consulta se interrumpe y la ejecución falla |
| Filas como máximo | 5 000 000 | El resultado se corta y se marca como truncado |

## Seguridad de los datos

Se configura por dataset, en la pestaña *Seguridad* de la consulta o de la tabla interna (permiso
*Editar*), y se aplica en el servidor en todas las vías: visor, cuadros de mando, descargas, API y
análisis con el LLM. Están exentos los superusuarios, quien puede editar la consulta y los *roles
exentos*.

### Seguridad de fila

Con *Activar la seguridad de fila*, cada usuario solo ve las filas que le corresponden. Cada regla es
«columna IN (valores)», para un rol o para *Todos los usuarios*, y los valores salen de:

- un **atributo** del usuario (usuario, correo, nombre o sus atributos, p. ej. `department` del
  directorio);
- una lista de **valores fijos**;
- una **tabla de mapeo** (tabla interna): los valores de la *columna con los valores* en las filas
  cuya *columna del usuario* es su nombre de usuario (u otro atributo).

Un usuario ve las filas que cumplen **todas** las reglas de **alguno** de sus roles; con varios
roles, la unión. **Sin ninguna regla que le aplique, no ve nada.**

![Seguridad de fila con una tabla de mapeo](img/seguridad.png)

Ejemplo: tabla interna «Delegados» con las columnas `usuario` y `provincia`, y una regla para
*Todos los usuarios*: `provincia` IN (tabla «Delegados», columna del usuario `usuario`, columna de
valores `provincia`). Cada delegado ve solo sus provincias; para cambiarlo basta con editar la
tabla.

### Reglas de agregación

Quien tenga un rol con regla de agregación solo ve **datos agregados**: debe agrupar, solo puede
agrupar y filtrar por las *columnas permitidas* y, con un *tamaño mínimo de grupo*, no ve los grupos
con menos filas. Con varios roles se aplica lo más permisivo.

### Datasets combinados

Un dataset combinado no tiene seguridad propia: al consultarlo se aplica la de cada consulta o tabla
que cruza (con el usuario que lo lee) **antes** del cruce. Para leerlo hace falta permiso sobre el
combinado y sobre cada uno de sus datos; si falta alguno, el mensaje dice cuál. Si alguno tiene
reglas de agregación, el combinado también, y solo se puede agrupar por las columnas permitidas de
ese dato. Los datasets combinados no se envían al LLM.

### Envío al LLM

Si las funciones con LLM están activas, en la misma pestaña se decide si los datos del dataset
pueden enviarse para su análisis:

- *Según la política*, *Permitir* o *No permitir*. Sin decidir, se sigue `CM_LLM__DATA_POLICY`:
  `strict` (por defecto) no envía; `local` sí.
- **Columnas enmascaradas**: sus valores nunca se envían (ni en estadísticas, ni en la muestra, ni en
  los cuadros, ni como ejemplos a los asistentes).

El LLM recibe solo lo que el usuario que pide el análisis puede ver, con su seguridad de fila y de
agregación. Cada análisis queda auditado (`llm.request`), sin el contenido.

## Ejecución de las consultas

Las consultas se ejecutan en segundo plano, en los **workers**, y su resultado se guarda como un
*snapshot* del dataset. Los visores y las descargas leen el último snapshot, no la fuente.

- **Planificación** (pestaña *Planificación* de la consulta): frecuencia (cron), zona horaria,
  valores de los parámetros y reintentos.
- **Ejecutar**: quien edita la consulta puede lanzarla cuando quiera desde la cabecera o la
  planificación, con los valores de los parámetros que elija.
- **Ejecución bajo demanda** (desactivada por defecto): permite que quien tenga el permiso
  *Ejecutar* sobre la consulta la lance, con un **intervalo mínimo** entre ejecuciones (300 s por
  defecto) para no sobrecargar la fuente.
- **Reintentos**: si falla la fuente, se reintenta con espera creciente (por defecto 3 veces, de
  30 s a 15 min).
- **Historial**: cada ejecución con su origen, quién la lanzó, valores, duración, filas y error. Una
  ejecución en cola o en curso se puede cancelar.
- **Historial de versiones** de cada consulta (pestaña *Historial*): quién cambió qué y cuándo,
  con restauración. Ver [Versiones](manual-usuario.md#versiones).

### Envíos de resultados

El resultado de las ejecuciones planificadas se puede enviar por **correo** o dejar en una
**carpeta de red** (ver [Envíos de los resultados](manual-usuario.md#envíos-de-los-resultados)).
Es la única vía por la que los datos salen de la aplicación sin que un usuario los descargue, así
que tiene controles propios:

- **Permiso**: además de poder editar la consulta, hace falta *Programar envíos*. Quien edita una
  consulta ya ve todos sus datos: el envío no aplica seguridad de fila.
- **Servidor de correo**: uno para toda la aplicación, en *Configuración → Correo*.
- **Destinos**: las carpetas de red, los servidores FTP y SFTP y los servicios REST los define
  quien tiene *Gestionar conexiones*, con su credencial; quien programa envíos solo elige uno de
  los activos y, en las carpetas, una subcarpeta.
- **Dominios permitidos**: si hay lista, solo se envía a esos dominios (y sus subdominios); se
  comprueba al guardar el envío y al enviar.
- **Ficheros grandes**: por encima del tamaño máximo de los adjuntos, el fichero se guarda en la
  aplicación y el correo lleva un enlace público `…/api/v1/public/files/<token>` que descarga sin
  iniciar sesión hasta que caduca. Solo se guarda la huella del token. Cada descarga queda en la
  auditoría con la IP, y el enlace se puede revocar desde el historial de entregas. Hace falta la
  *URL pública* de la aplicación; sin ella, esas entregas fallan.
- **Reintentos**: un fallo pasajero (sin conexión con el servidor de correo, la carpeta, el
  servidor FTP o SFTP o el servicio REST; código SMTP 4xx o FTP 4xx; HTTP 408, 429 o 5xx) se
  reintenta como las ejecuciones (`CM_WORKER__*`). Una dirección rechazada, un dominio no
  permitido o una contraseña incorrecta, no.
- **Reenviar**: desde el historial de entregas, quien tiene *Programar envíos* puede repetir una
  entrega terminada. Usa el mismo resultado (no vuelve a ejecutar la consulta) y la configuración
  actual del envío; queda como una entrega nueva, «Reenviada por» quien la pidió. No se puede si
  la retención ya ha borrado ese resultado.
- **Auditoría**: `delivery.create`, `delivery.update` y `delivery.delete` (la configuración del
  envío), `delivery.send` (cada entrega: direcciones, fichero, filas, bytes y resultado, nunca los
  datos), `delivery.resend`, `delivery.download` y `delivery.link_revoke`; y
  `delivery_target.create`, `.update`,
  `.test` y `.delete` para los destinos. El cuadro de uso muestra las entregas como «Envío».

#### Destinos de los envíos

En *Administración → Conexiones → Destinos*. Cada destino tiene un nombre, un tipo, una dirección
y una credencial, y lo pueden usar los envíos de cualquier consulta. Un destino **inactivo** no se
ofrece en los envíos nuevos, y los envíos que ya lo usan fallan. No se puede borrar uno en uso.

![Destinos de los envíos](img/destinos.png)

- **Carpeta de red** (SMB 2 y 3): `\\servidor\recurso` o `\\servidor\recurso\carpeta`, con el
  puerto (445) y, si se quiere, *Exigir cifrado SMB 3*. La credencial es un usuario con permiso
  para crear, renombrar y borrar ficheros en la carpeta; si es de un dominio, `DOMINIO\usuario` o
  `usuario@dominio` (NTLM; sin Kerberos). La carpeta del destino debe existir; las subcarpetas de
  cada envío se crean solas.
- **Probar destino**: DNS, conexión TCP, inicio de sesión y escritura de un fichero de prueba
  (`.cuadro-mando-prueba-….txt`), que se borra. Si falla, indica el paso y qué revisar
  (`SMB-auth`, `SMB-recurso`, `SMB-escritura`, `SMB-cifrado`; ver
  [errores conocidos](errores-conocidos.md)).
- **FTP**: `ftp://servidor/carpeta` (puerto 21). Por defecto **FTPS explícito** (`AUTH TLS`, con
  canal de datos cifrado) y verificando el certificado; se puede añadir la CA de la empresa en
  PEM o, si no queda otra, no verificarlo. *Usar TLS* desactivado envía la contraseña sin cifrar
  (la prueba lo avisa). *Modo pasivo* viene activado; quítalo solo si el servidor lo pide. La
  carpeta es relativa a la de inicio del usuario y las subcarpetas se crean solas. Códigos
  `FTP-auth`, `FTP-carpeta`, `FTP-escritura` y `FTP-datos`.
- **SFTP**: `sftp://servidor/carpeta` (puerto 22), con una credencial de contraseña o de clave SSH.
  La carpeta es relativa a la de inicio del usuario. Para evitar suplantaciones se guarda la
  **huella** del servidor (`SHA256:…`): la primera vez, *Probar destino* la muestra con un aviso y
  el botón *Aceptar la huella …*, que la copia al campo; compruébala con la del servidor
  (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`) y guarda el destino. Sin huella los envíos
  fallan, y si el servidor cambia de clave fallan con `SFTP-huella` hasta que se acepte la nueva.
  Otros códigos: `SFTP-auth`, `SFTP-carpeta` y `SFTP-escritura`.
- En FTP y SFTP el fichero también se sube como `nombre.part` y se renombra al terminar,
  sustituyendo al que haya.
- **Servicio REST**: la URL a la que se envía (`https://servicio/api/ficheros`), con POST o PUT. El
  fichero va **en un formulario** (*multipart*, en el campo `file` o el que se indique) o **como
  cuerpo** de la petición, con su tipo y su nombre en `Content-Disposition` (en JSON, el array de
  filas). La autenticación es la de las fuentes REST: ninguna, básica, *token*, clave de API (en
  una cabecera o en la URL) u OAuth2 *client credentials*, con el secreto en la credencial; sin
  autenticación no hace falta credencial. También admite cabeceras fijas, un proxy, la CA propia y
  el tiempo máximo de espera (120 s). Un 2xx es una entrega correcta; las redirecciones no se
  siguen (llevarían la credencial a otro sitio). La prueba **no envía datos**: comprueba la red, el
  TLS y el token OAuth2 y, si se indica una **ruta de prueba** (`/api/salud`), le hace un GET con la
  autenticación del destino. Códigos `REST-token`, `REST-auth` y `REST-respuesta`.

### Retención de resultados

Cada consulta conserva sus resultados correctos según una política **Abuelo-Padre-Hijo**:

| Variable | Por defecto | Qué conserva |
| --- | --- | --- |
| `CM_DATASETS__KEEP_SNAPSHOTS` | 3 | Los últimos resultados, siempre |
| `CM_DATASETS__RETENTION_DAILY` | 0 | El último de cada uno de los N días más recientes con resultados |
| `CM_DATASETS__RETENTION_WEEKLY` | 0 | El último de cada una de las N semanas (de lunes a domingo) |
| `CM_DATASETS__RETENTION_MONTHLY` | 0 | El último de cada uno de los N meses |

- Por defecto solo se guardan los 3 últimos, como hasta ahora. Una política habitual para
  consultas diarias es 3 últimos, 7 días, 4 semanas y 12 meses: unos 25 resultados por consulta.
- Los periodos se cuentan entre los que **tienen resultados**: si una consulta deja de ejecutarse,
  su historial no se borra con el tiempo. Los días se cuentan en la zona horaria de la
  planificación de la consulta (o `CM_WORKER__TIMEZONE`).
- Quien edita una consulta puede darle una retención propia en *Planificación → Retención de
  resultados*. Se aplica al momento: se borran los resultados que dejan de conservarse.
- La retención se aplica tras cada ejecución. Las ejecuciones fallidas se guardan mientras sean
  más recientes que el más antiguo de los últimos resultados correctos.
- El historial de ejecuciones indica por qué se conserva cada resultado (*Últimos*, *Diaria*,
  *Semanal*, *Mensual*). Calcula el disco multiplicando el tamaño de un resultado por los que se
  conservan.

Si las ejecuciones se quedan en cola, revisa *Estado del sistema → Workers y planificador*.

## Tokens de API y cuentas de servicio

Los **tokens** permiten a otras aplicaciones descargar datos o cargar tablas internas con los
permisos de un usuario.

- Cada usuario crea los suyos en su menú → *Tokens de API*, con un nombre, una caducidad (máximo
  `CM_AUTH__API_TOKEN_MAX_DAYS`, 365 días) y sus **ámbitos**: *Lectura* (descargas) o *Carga*
  (tablas internas). El valor se muestra una sola vez.
- El token actúa con los permisos de su usuario, limitados por sus ámbitos. Deja de valer si se
  revoca, si caduca o si el usuario se desactiva. La lista muestra el último uso.
- Para integraciones, usa una **cuenta de servicio** (*Usuarios → Nueva cuenta de servicio*): no
  inicia sesión, recibe roles como cualquier usuario y sus tokens los crea un administrador.
- Los tokens no sirven para administrar: eso exige sesión web.

Cada llamada con un token queda en la auditoría (`api.call`), salvo con `CM_AUDIT__API_CALLS=false`.

## Auditoría

*Administración → Auditoría* (permiso *Ver auditoría*) muestra, con filtros por usuario, acción,
resultado, objeto y fechas:

![Auditoría](img/auditoria.png)

- inicios y cierres de sesión (los fallidos, con el motivo) y cambios de contraseña;
- todos los cambios de administración: usuarios, roles, permisos, conexiones, seguridad de datos y
  tokens;
- el uso: cuadros vistos, consultas ejecutadas (con duración, filas y error), descargas, llamadas a
  la API y peticiones al LLM.

Nunca se guardan contraseñas, valores de tokens ni el contenido enviado al LLM. Los eventos no se
pueden modificar; se conservan `CM_AUDIT__RETENTION_DAYS` días (365; 0, siempre) y *Descargar*
exporta la selección (CSV, Excel o JSON).

El cuadro de mando **«Uso de la aplicación»**, enlazado desde la auditoría, resume los usuarios
activos, las vistas, las descargas, las ejecuciones y los errores. Se actualiza cada 15 minutos.
Lo ven quienes tienen *Ver auditoría* y se puede compartir con otros roles.

## Estado del sistema y diagnóstico

*Administración → Estado del sistema* (permiso *Gestionar conexiones*) comprueba a la vez:

![Estado del sistema](img/estado.png)

| Apartado | Qué comprueba |
| --- | --- |
| BBDD interna | Conexión y migraciones al día |
| Almacenamiento | Escritura y lectura; espacio libre |
| Cifrado de credenciales | Clave maestra; credenciales que no se pueden descifrar o pendientes de rotar |
| Configuración | Valores fijados en la administración y variables del entorno que ya no mandan |
| Redis | Conexión, memoria y política de expulsión |
| Workers y planificador | Que están vivos y los trabajos en cola |
| LDAP y LLM | Los mismos pasos que *Probar LDAP* y *Probar LLM* |
| Fuentes de datos | Cada conexión activa (los pasos de *Probar conexión*) |
| Destinos de los envíos | Cada destino activo (los pasos de *Probar destino*: en carpetas, FTP y SFTP escribe y borra un fichero de prueba) |

Los apartados que fallan se muestran abiertos, con la causa y qué revisar. Si la aplicación no
arranca o no se puede entrar, la misma comprobación está en la línea de comandos (`diag`, ver el
[manual de despliegue](manual-despliegue.md#diagnóstico)).

**Probar LLM** (en *Conexiones*) revisa la configuración del LLM, la red, la clave y que responde
cada modelo configurado, también con las funciones desactivadas. Con LiteLLM revisa además si la
clave está bloqueada, caducada o sin presupuesto, y si `max_tokens` y el contexto del análisis
caben en los límites de cada modelo.

### Página de inicio

Cada usuario ve en *Inicio* la bienvenida y los destacados de la organización (ver
[Bienvenida y destacados](#bienvenida-y-destacados)), sus favoritos, lo que ha usado recientemente y
las consultas planificadas que puede editar (ver el [manual de usuario](manual-usuario.md#inicio)).
Para la administración:

- **Estado compacto**: con el permiso *Ver el estado del sistema en el inicio*, una línea con la
  BBDD interna, Redis, los workers y el planificador. Son comprobaciones ligeras (las de
  `/health/ready` y los latidos de los procesos), sin probar conexiones ni destinos. Ningún rol lo
  tiene al instalar: dalo a quien vigile la aplicación. El enlace a *Estado del sistema* solo sale a
  quien tiene *Gestionar conexiones*.
- **Planificador «Parado»**: no late, pero no hay consultas planificadas activas, así que no hace
  falta. Con alguna activa sale *No disponible*.
- **Usados recientemente** sale de la auditoría (90 días como mucho): si se conserva menos tiempo
  (`CM_AUDIT__RETENTION_DAYS`), se ve menos historia.

## Apariencia

*Administración → Apariencia* (permiso *Configurar la apariencia*) cambia la identidad de la
aplicación para todos los usuarios: nombre, organización, logotipos, colores, tipografía, cabecera,
pie y un aviso en la pantalla de acceso. La vista previa de la derecha muestra el resultado antes de
guardar.

![Apariencia](img/apariencia.png)

| Grupo | Qué se configura |
| --- | --- |
| Identidad | Nombre (cabecera, pie y título de las pestañas), subtítulo, organización (texto alternativo del logo y título de las pestañas), logotipo para fondo claro, logotipo para fondo de color (cabecera de color y modo oscuro) e icono de la pestaña |
| Colores | 14 colores para el modo claro y otros 14 para el oscuro: marca, enlace, texto, fondos, foco y colores de estado |
| Tipografía | Pila de fuentes CSS (solo fuentes instaladas en los equipos, terminada en una genérica) y la de ancho fijo |
| Forma y cabecera | Cabecera clara o de color de marca; claro y oscuro (lo elige cada usuario) o solo claro; redondeo de controles y tarjetas |
| Pie y avisos | Unidad responsable, enlace a la declaración de accesibilidad, texto y enlace de soporte; aviso bajo el botón de entrar |

**Contraste.** Cada color muestra su contraste con el fondo que le corresponde, y la pantalla lista
los pares que no llegan al mínimo de WCAG 2.1 AA (4,5:1 para texto, 3:1 para bordes, foco y
marca). El servidor hace la misma comprobación y no guarda una configuración que no cumpla. El texto
de los botones (blanco o negro) se elige solo según el color de marca.

**Imágenes.** SVG, PNG o WebP de hasta 256 KB (el icono, SVG o PNG). Se guardan al subirlas, sin
pulsar *Guardar*. Los SVG con scripts, enlaces externos o manejadores de eventos se rechazan: sube
el SVG oficial tal cual, sin redibujarlo. Sobre la cabecera de color y en modo oscuro solo se
muestra el logotipo para fondo de color: si no se ha subido, no se pone ninguno.

**Exportar e importar.** *Exportar* descarga un JSON con la configuración y las imágenes, para
copiarla a otra instalación con *Importar*. También se puede importar solo la configuración, sin la
clave `images` (las imágenes no se tocan). *Restaurar valores por defecto* recupera la apariencia
genérica y conserva las imágenes. Todos los cambios quedan en la auditoría.

Los valores del Ayuntamiento de Valladolid, con su JSON listo para importar, están en el
[plan de estilos](plan-estilos.md#valores-para-el-ayuntamiento-de-valladolid).

### Bienvenida y destacados

La pestaña *Página de inicio* de *Apariencia* (mismo permiso) configura lo que ven todos en su
inicio, además de lo suyo:

![Página de inicio en Apariencia](img/pagina-inicio.png)

- **Texto de bienvenida**: hasta 2.000 caracteres sin formato (cada salto de línea es un párrafo)
  y hasta 6 enlaces (`https://`, `mailto:` o una ruta de la aplicación, como `/cuadros/12`). Vacío,
  no se muestra nada. No sale en la pantalla de acceso, que es pública: solo la ven los usuarios
  con sesión.
- **Destacados**: cuadros, consultas, tablas o datos combinados **para todos** (sin roles) **o para
  unos roles**, en el orden de la lista (flechas para subir y bajar). Se eligen entre los que puede
  ver quien configura.
- **Destacar no da permisos**: cada usuario solo ve los destacados que puede ver. Al guardar, la
  lista avisa de los roles elegidos que no tienen ningún permiso sobre el objeto y de los cuadros
  sin publicar; compártelos desde el propio objeto.
- Al borrar un objeto o un rol, sus destacados desaparecen. Los cambios quedan en la auditoría
  (`appearance.update`, apartado `home`). No se exportan con la apariencia: apuntan a objetos de
  esta instalación.

## Configuración

*Administración → Configuración* (permiso *Configurar la aplicación*) cambia sin reiniciar las
políticas y los límites de la aplicación. Hay una pestaña por grupo: autenticación y sesiones,
LDAP, LLM, conexiones, datasets y descargas, tablas internas, planificador, auditoría y correo.

![Configuración](img/configuracion.png)

Cada campo muestra su ayuda, el valor por defecto, la variable del entorno equivalente y de dónde
sale el valor:

| Origen | Significado |
| --- | --- |
| *Por defecto* | Nunca se ha cambiado |
| *Administración* | Fijado aquí (o copiado del entorno en la primera instalación) |
| *Entorno* | El grupo aún no está en la base de datos: cada proceso usa su variable. Al guardar el grupo, pasa a la base de datos |

El botón de la flecha circular devuelve un campo a su valor por defecto al guardar, y *Restablecer
el grupo* lo hace con todos. El valor por defecto es el de la aplicación, no el del entorno. Si
una variable sigue en el `.env` con otro valor, el campo lo avisa: se ignora y se puede quitar.
Los cambios se validan antes de guardar: un valor fuera de rango, un cron o una zona horaria que no
existen se marcan en el campo. Todos los procesos los aplican en 10 segundos como mucho, y quedan en
la auditoría con el valor anterior y el nuevo.

**Contraseñas y claves.** La contraseña de la cuenta de servicio de LDAP, la del servidor de correo y la clave del LLM se
guardan cifradas y no se vuelven a mostrar: el campo dice si están configuradas. Escribe otra para
cambiarla o pulsa *Borrar* para quitarla. Hace falta la clave maestra (`CM_SECRETS__MASTER_KEY`).

**Probar con estos valores.** En las pestañas de LDAP, LLM y correo prueba la configuración del
formulario antes de guardarla, con los mismos pasos que *Probar LDAP* y *Probar LLM*. En LDAP se
puede indicar además un usuario y su contraseña.

**Correo.** El servidor SMTP de los envíos: servidor, puerto, seguridad (*starttls* en el 587,
*tls* en el 465 o *none*, sin cifrar, solo para servidores internos), usuario y contraseña,
remitente, CA propia, tamaño máximo de los adjuntos, dominios permitidos, URL pública para los
enlaces de descarga y su validez. *Probar con estos valores* comprueba DNS, TCP, TLS y el inicio
de sesión y, con una dirección, envía un correo de prueba. Los errores reconocidos están en
[Errores reconocidos](errores-conocidos.md).

**Modelos del LLM.** *Cargar modelos del servidor* pide al servidor la lista de modelos que permite
la clave (con sus límites, si es LiteLLM). Los campos de modelo los ofrecen al escribir, aunque
también admiten cualquier nombre. La petición la hace el servidor de la aplicación: la clave no
llega al navegador.

**No quedarse fuera.** Si entras con un usuario del directorio, no puedes desactivar LDAP ni poner
un grupo requerido del que no eres miembro: la pantalla lo avisa y pide confirmación (*Guardar de
todas formas*). Los usuarios locales siguen entrando aunque LDAP falle. Por eso conviene que haya
siempre un superusuario local.
