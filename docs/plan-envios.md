# Plan: envío de los resultados a otros sistemas (#100)

Análisis y plan de [#100](https://github.com/bbaixauli/cuadro-mando/issues/100). Este documento no
cambia nada de la aplicación. La issue pide que, de forma opcional, el resultado de una consulta
planificada se exporte en Excel, CSV o JSON y se entregue:

1. por **correo** a una o varias direcciones, con el asunto que se defina;
2. en una **carpeta de red**, con credenciales que se puedan compartir entre varias exportaciones
   y consultas;
3. en un servidor **FTP o SFTP**;
4. a un **servicio web REST**.

**Progreso**: decisiones tomadas el 24/12/2026 (al final). Las cuatro fases están hechas:
base y correo, destinos y carpetas de red, FTP/FTPS/SFTP, y REST con *Reenviar* y los destinos en
*Estado del sistema* y `diag`.

## Estado actual

- **Planificación**: cada consulta puede tener una planificación (`query_schedule`) con cron, zona
  horaria, valores de los parámetros y reintentos. El planificador encola `run_query` y el worker
  materializa el resultado en un *snapshot* Parquet (`dataset_snapshot`), con su historial,
  reintentos, cancelación y auditoría (`query.execute`).
- **Exportación**: ya se generan CSV, Excel y JSON con las etiquetas y los formatos de las columnas
  de la consulta (`datasets/export.py`, `datasets/exporting.py`). Hay exportaciones asíncronas que
  prepara el worker (`dataset_export`), con caducidad y límite de filas
  (`CM_DATASETS__EXPORT_MAX_ROWS`).
- **Credenciales**: `db_credential` guarda usuario y contraseña cifrados con la clave maestra y se
  reutiliza en varios servidores. La API nunca devuelve la contraseña y
  `cuadro-mando-db rotate-secrets` la vuelve a cifrar.
- **Servicios REST**: las fuentes REST (#38) ya resuelven autenticación (básica, *bearer*, clave en
  cabecera o parámetro, OAuth2 *client credentials*), cabeceras fijas, proxy y CA propia.
- **Diagnóstico por pasos** (#92): DNS, TCP, TLS y la prueba propia de cada integración, con pistas
  de qué revisar. Lo usan *Probar conexión*, *Probar LDAP* y *Probar LLM*.
- **Configuración desde la administración** (#98): grupos editables sin reiniciar, con secretos
  cifrados. Encaja ahí la configuración del servidor de correo.
- **Seguridad de datos**: quien puede **editar** una consulta ve todos sus datos (sin seguridad de
  fila ni agregación obligatoria). No hay hoy ninguna vía para que los datos salgan de la aplicación
  sin que un usuario los descargue.

Que los datos salgan solos hacia otros sistemas es lo nuevo y lo más delicado. El diseño parte de
ahí: quién puede programar un envío, a qué destinos y con qué rastro.

## Conceptos

- **Destino**: un sitio al que se puede entregar, definido una vez por la administración: el
  servidor SFTP de Contabilidad, la carpeta compartida de Urbanismo, el servicio REST de la
  plataforma de datos abiertos… Tiene tipo, dirección, credencial y opciones (CA, proxy, huella del
  servidor SSH). Se prueba con un botón, como las conexiones.
- **Credencial**: usuario y contraseña (o clave privada SSH), cifrada y reutilizable en varios
  destinos. Se generaliza la credencial de las conexiones: la misma lista sirve para las fuentes de
  datos y para los destinos, como pide la issue («que se puedan compartir»).
- **Envío**: lo que se configura en una consulta planificada. Dice a qué destino, en qué formato,
  con qué nombre de fichero y, según el tipo, a qué subcarpeta o ruta, o a qué direcciones y con
  qué asunto. Una consulta puede tener varios envíos.
- **Entrega**: cada vez que se ejecuta un envío. Queda su resultado (correcto, fallido, omitido),
  el error, el tamaño, las filas y los reintentos.

El correo es un caso especial: hay un solo **servidor de correo** para toda la aplicación, en
*Administración → Configuración*. Cada envío por correo solo indica las direcciones, el asunto y el
texto.

## Diseño

### Cuándo se envía

1. El worker termina `run_query` con éxito y el snapshot es de una ejecución **planificada**.
2. Por cada envío activo de la consulta encola un mensaje `deliver(envío, snapshot)`. Es un actor
   aparte: si falla el SFTP, se reintenta la entrega, no la consulta.
3. La entrega genera el fichero desde el snapshot con el mismo código que las descargas y lo
   entrega. Reintenta con espera creciente (los reintentos de `CM_WORKER__*`) y deja constancia en
   el historial y en la auditoría.

Solo se envían los resultados de las ejecuciones **planificadas**: *Ejecutar ahora* no entrega
nada. Opciones de cada envío:

- **Si no hay filas**: enviar igualmente (por defecto) u omitir la entrega.
- **Si la ejecución falla**: avisar por correo a una lista de direcciones. Es opcional y vale
  para cualquier tipo de envío.

### Qué se envía

- **Lo que genera la consulta** con los valores de los parámetros de su planificación: el snapshot
  completo, con las etiquetas y los formatos de las columnas. No se aplica seguridad de fila: el
  envío lo configura quien edita la consulta, que ya ve todos sus datos.
- **Formato**: CSV (separador `,` o `;`), Excel o JSON. Opcionalmente, comprimido en ZIP.
- **Límite**: `CM_DATASETS__EXPORT_MAX_ROWS`, igual que las descargas. Si se supera, se entrega lo
  que cabe y la entrega queda marcada como truncada, con aviso.
- **Plantillas** (nombre del fichero, ruta, asunto y texto del correo): `{consulta}`, `{fecha}` (con
  formato opcional, `{fecha:%Y%m%d}`), `{filas}` y el valor de cada parámetro de la planificación,
  `{param.provincia}`. Por ejemplo `ventas-{param.provincia}-{fecha:%Y%m%d}`. Por defecto, el mismo
  nombre que las descargas. Los valores se limpian para que no puedan cambiar de carpeta.

### Mecanismos

| Tipo | Biblioteca | Detalles |
| --- | --- | --- |
| Correo | `smtplib` (estándar) | Servidor, puerto, STARTTLS o TLS, usuario y contraseña en *Configuración*; remitente fijo. Por envío: direcciones (para y copia oculta), asunto y texto, con la fecha y las filas como variables. El fichero va adjunto hasta un tamaño máximo (10 MB por defecto). Si lo supera, no se adjunta: el correo lleva un **enlace público** de descarga (ver más abajo) |
| Carpeta de red | `smbprotocol` (Python puro, SMB 2/3) | `\\servidor\recurso\subcarpeta` con credencial (NTLM). Sin Kerberos ni carpetas montadas |
| FTP / FTPS | `ftplib` (estándar) | FTP explícito con TLS (recomendado) o sin cifrar (se marca y se audita, como `tls_mode=require` en las conexiones) |
| SFTP | `paramiko` | Contraseña o clave privada. Se verifica la **huella del servidor**: *Probar* la muestra y se guarda al aceptarla; si cambia, la entrega falla |
| REST | `httpx2` (ya en uso) | URL, método (POST o PUT) y la autenticación de las fuentes REST. El fichero va en *multipart* o como cuerpo (en JSON, el array de filas). Cuenta como correcta una respuesta 2xx |

La escritura es **atómica** donde el protocolo lo permite: se sube como `nombre.part` y se renombra
al terminar, para que quien recoge el fichero no lea uno a medias. Si ya existe uno con el mismo
nombre se sustituye, porque la plantilla lleva la fecha.

### Enlace público para los ficheros grandes

Cuando el fichero supera el tamaño máximo de los adjuntos:

- Se guarda en el almacenamiento de la aplicación (como las exportaciones) y el correo lleva un
  enlace `https://<aplicación>/api/v1/public/files/<token>` que descarga sin iniciar sesión.
- El token es aleatorio (256 bits); en la BBDD solo se guarda su huella (SHA-256), como los tokens
  de API. Caduca a los días configurados (7 por defecto) y después se borra el fichero.
- Cada descarga queda en la auditoría (`delivery.download`, con la IP). Desde el historial de
  entregas se puede **revocar** un enlace.
- Hace falta la **URL pública** de la aplicación (en *Configuración → Correo*). Sin ella, un fichero
  que no cabe hace fallar la entrega con ese motivo.

Quien tenga el enlace puede descargar el fichero: es lo que se ha decidido, y el manual lo avisa.

### Permisos y control

- **Destinos y credenciales**: los gestiona quien tiene *Gestionar conexiones*, igual que los
  servidores y las credenciales de las fuentes.
- **Envíos de una consulta**: permiso nuevo **«Programar envíos»** (`deliveries.manage`), además de
  poder editar la consulta. Sacar datos de la aplicación es distinto de editar una consulta, y así
  se puede dar a pocos.
- **Correo a dominios permitidos**: en *Configuración*, una lista de dominios
  (`empresa.es, ayto.es`). Vacía, cualquier dirección.
- **Auditoría**: `delivery.update` (crear, cambiar o borrar un envío, con su configuración sin
  secretos) y `delivery.send` (cada entrega: destino, ruta o direcciones, fichero, filas, bytes,
  resultado; nunca los datos). El cuadro de uso los muestra como un tipo de uso más.
- **Historial**: en la consulta, junto a sus ejecuciones, cada entrega con su estado y su error.
  *Reenviar* repite una entrega con el mismo snapshot (que es de una ejecución planificada).

### Pantallas

- *Administración → Conexiones*: una pestaña **Destinos** (lista, alta, edición, *Probar*) junto a
  servidores, credenciales y conexiones. Las credenciales pasan a llamarse «Credenciales», sin
  «de BBDD», y pueden llevar una clave SSH.
- *Planificación* de la consulta: un apartado **Envíos** con la lista y un formulario por tipo
  (destino, formato, nombre del fichero, ruta o direcciones y asunto, opciones).
- *Administración → Configuración*: un grupo **Correo** (servidor, remitente, tamaño máximo de los
  adjuntos, dominios permitidos, URL pública y caducidad de los enlaces) con *Probar con estos valores*, que envía un correo de prueba.

### Diagnóstico

*Probar destino* sigue el modelo de #92, con un paso por cada comprobación:

1. DNS, TCP y TLS (o la huella SSH).
2. Inicio de sesión.
3. Escritura en la carpeta o ruta: sube un fichero pequeño y lo borra. En REST, una petición de
   prueba opcional.

Los destinos aparecen también en *Estado del sistema* y en `cuadro-mando-diag`.

### Datos

Migración nueva, en PostgreSQL y Oracle:

- `delivery_target`: tipo, nombre, dirección, opciones JSON, `credential_id`.
- `query_delivery`: `query_id`, `target_id` (vacío en el correo), tipo, formato, plantilla del
  nombre, opciones JSON (ruta, direcciones, asunto…), activo, también a mano, si no hay filas.
- `delivery_run`: entrega con `snapshot_id`, estado, intento, filas, bytes, truncada, error y
  fechas; y, si lleva enlace público, la huella del token, el fichero y su caducidad.
- `db_credential`: columnas nuevas `kind` (contraseña o clave SSH) y `private_key_encrypted`, que
  también entra en `rotate-secrets`.

## Pruebas

- **Unitarias**: plantillas, generación del fichero, ZIP, adjuntos por encima del límite (enlace
  público), dominios permitidos y decisión de omitir sin filas.
- **Integración**, con contenedores como en LDAP:
  - SMTP con `aiosmtpd` en proceso;
  - SFTP (`atmoz/sftp`), FTP y FTPS (`pyftpdlib` en proceso) y SMB (Samba);
  - REST contra el servidor simulado de las pruebas.
  Se comprueban reintentos, escritura atómica, huella SSH cambiada y credenciales erróneas.
- **E2E**: el stack de pruebas suma Mailpit (correo con interfaz y API) y un SFTP. Una consulta
  planificada con dos envíos, cuyos ficheros se comprueban en Mailpit y en el SFTP. Con axe en las
  pantallas nuevas y capturas para el manual.

## Fases

Cuatro PR, cada una con sus pruebas y su documentación:

1. **Base y correo**:
   - modelo, migración y actor `deliver` con su historial;
   - grupo *Correo* en *Configuración* y envío por correo, con el enlace público;
   - permiso, auditoría y apartado *Envíos* en la planificación (solo correo);
   - E2E con Mailpit.
2. **Destinos y carpetas de red**:
   - credenciales generalizadas;
   - destinos en *Conexiones* con *Probar*;
   - carpeta de red SMB.
3. **FTP, FTPS y SFTP**: con la huella SSH y la clave privada en las credenciales.
4. **REST**, *Reenviar*, *Estado del sistema* y `diag`, y el manual completo. Cierra #100.

## Decisiones

Tomadas el 24/12/2026:

1. **Permiso nuevo** «Programar envíos» (`deliveries.manage`), además de poder editar la consulta.
2. **Un servidor de correo** para toda la aplicación, en *Configuración*.
3. **Dominios permitidos** para el correo; la lista vacía permite cualquier dirección.
4. **Ficheros grandes**: no se intenta adjuntarlos; el correo lleva un enlace público de descarga
   de la aplicación, con caducidad.
5. **Carpeta de red**: SMB con credenciales; sin Kerberos ni carpetas montadas.
6. **Solo ejecuciones planificadas.**
7. **Datos**: lo que genera la consulta con los valores de los parámetros de su planificación, que
   también se pueden usar en el nombre del fichero, la ruta y el asunto.
