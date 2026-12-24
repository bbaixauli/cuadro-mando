# Errores reconocidos en las pruebas de integraciones

<!-- Generado con `cuadro-mando-diag --catalog`; no editar a mano. -->

Las pruebas por pasos (servidores y conexiones de BBDD, LDAP, LLM, estado del sistema y `cuadro-mando-diag`) marcan cada fallo con un código y, si lo reconocen, una pista de qué revisar. Esta es la lista completa.

## Códigos de los pasos

| Código | Significado |
|---|---|
| `DNS` | El nombre del servidor no se resuelve desde el contenedor. |
| `TCP-rechazada` | No hay nada escuchando en ese puerto. |
| `TCP-tiempo` | El puerto no responde: suele ser un cortafuegos o la VPN. |
| `TCP-ruta` | No hay ruta de red hasta el servidor. |
| `TLS` | El certificado no se puede verificar (otra causa; el mensaje la indica). |
| `TLS-autofirmado` | Certificado autofirmado o de una CA privada: falta la CA. |
| `TLS-CA` | El certificado lo firma una CA que no es de confianza. |
| `TLS-caducado` | El certificado ha caducado o aún no es válido. |
| `TLS-nombre` | El certificado no es para el nombre usado en «Host». |
| `TLS-protocolo` | Falla la negociación TLS: el puerto no habla TLS o no hay versión común. |
| `PROTOCOLO` | En ese puerto responde otro servicio o motor (p. ej. otro tipo de BBDD, HTTP). |
| `SSL` | El servidor de BBDD responde, pero no tiene TLS activado. |
| `ESQUEMA` | El esquema por defecto de la conexión no existe o no se puede usar. |
| `ORA-12505` | Oracle: no es un SID de ese listener (puede ser un nombre de servicio). |
| `ORA-12514` | Oracle: el valor no es un servicio de ese listener (puede ser un SID). |
| `LDAP-config` | Configuración LDAP incompleta o no válida (CM_LDAP__*). |
| `LDAP-starttls` | El servidor LDAP no acepta StartTLS. |
| `LDAP-usuario` | El usuario no se encuentra con la base y el filtro configurados. |
| `LDAP-ambiguo` | El filtro encuentra varias entradas para el mismo usuario. |
| `LDAP-grupo` | El usuario no pertenece al grupo requerido (CM_LDAP__REQUIRED_GROUP). |
| `LDAP-filtro` | El filtro de búsqueda de usuarios o grupos no es válido. |
| `LDAP-<n>` | El directorio responde con el código de resultado LDAP <n>. |
| `LLM-config` | Configuración del LLM incompleta o no válida (CM_LLM__*). |
| `LLM-401` | La clave del LLM no es válida o ha caducado. |
| `LLM-403` | La clave del LLM no tiene permiso (o lo deniega el proxy). |
| `LLM-404` | No hay una API compatible con OpenAI en la URL configurada. |
| `LLM-429` | Límite de peticiones o de gasto de la clave. |
| `LLM-<5xx>` | El LLM o el proxy fallan al atender la petición. |
| `LLM-modelo` | El modelo no existe o la clave no puede usarlo. |
| `LLM-clave` | La clave virtual de LiteLLM está bloqueada o caducada. |
| `LLM-tiempo` | El LLM no responde a tiempo. |
| `CORREO-config` | Configuración del correo incompleta (CM_MAIL__HOST o CM_MAIL__FROM_ADDRESS). |
| `CORREO-dominio` | La dirección no está en los dominios permitidos (CM_MAIL__ALLOWED_DOMAINS). |
| `CORREO-starttls` | El servidor SMTP no acepta STARTTLS en ese puerto. |
| `CORREO-auth` | El servidor SMTP no acepta el usuario o la contraseña, o no admite AUTH. |
| `CORREO-remitente` | El servidor SMTP no deja enviar en nombre del remitente. |
| `CORREO-destinatario` | El servidor SMTP rechaza la dirección (p. ej. no permite el reenvío). |
| `SMB-auth` | La carpeta de red no acepta el usuario o la contraseña. |
| `SMB-cifrado` | El servidor de la carpeta de red no admite el cifrado SMB 3. |
| `SMB-recurso` | No existe el recurso compartido o la carpeta del destino. |
| `SMB-escritura` | El usuario no puede crear, renombrar o borrar ficheros en la carpeta. |
| `FTP-tls` | El servidor FTP no admite TLS explícito (AUTH TLS). |
| `FTP-auth` | El servidor FTP no acepta el usuario o la contraseña. |
| `FTP-carpeta` | No existe la carpeta del destino en el servidor FTP. |
| `FTP-escritura` | El usuario no puede crear, renombrar o borrar ficheros en la carpeta FTP. |
| `FTP-datos` | Falla la conexión de datos (modo pasivo o activo, cortafuegos). |
| `SFTP-huella` | La huella del servidor SFTP no es la guardada en el destino. |
| `SFTP-auth` | El servidor SFTP no acepta el usuario, la contraseña o la clave. |
| `SFTP-carpeta` | No existe la carpeta del destino en el servidor SFTP. |
| `SFTP-escritura` | El usuario no puede crear, renombrar o borrar ficheros en la carpeta SFTP. |
| `REST-token` | El servidor de OAuth2 no da el token (URL, client_id, secreto o ámbito). |
| `REST-auth` | El servicio REST del destino rechaza la autenticación (401 o 403). |
| `REST-respuesta` | La ruta de prueba del servicio REST no responde 2xx. |
| `PROXY-407` | El proxy HTTP pide usuario y contraseña. |
| `BBDD-migraciones` | La BBDD interna no tiene las migraciones al día. |
| `CLAVE-maestra` | Hay credenciales cifradas, pero no hay clave maestra. |
| `CLAVE-desconocida` | Hay credenciales cifradas con una clave maestra no configurada. |
| `WORKER-ninguno` | No hay ningún worker activo: los trabajos se quedan en cola. |
| `PLANIFICADOR-ninguno` | No hay planificador activo y hay consultas planificadas. |

## Mensajes de error reconocidos

Se busca el primer patrón (expresión regular, sin distinguir mayúsculas) que aparece en el mensaje original del driver o del servidor.

### Oracle

| Código | Mensaje | Causa | Qué revisar |
|---|---|---|---|
| `ORA-12514` | `DPY-6001\|ORA-12514` | El listener no conoce ese nombre de servicio. | Si el valor es un SID, elige «Conectar por: SID» en el servidor. Si no, revisa el SERVICE_NAME en el tnsnames.ora o pregunta al DBA (lsnrctl services). |
| `ORA-12505` | `DPY-6003\|ORA-12505` | El listener no conoce ese SID. | Si el valor es un nombre de servicio, elige «Conectar por: Nombre de servicio». Si no, revisa el SID en el tnsnames.ora o pregunta al DBA. |
| `ORA-01017` | `ORA-01017` | Usuario o contraseña incorrectos (o el usuario no puede conectarse). | Revisa la credencial. En Oracle la contraseña distingue mayúsculas y minúsculas. |
| `ORA-28000` | `ORA-28000` | La cuenta de Oracle está bloqueada. | Pide al DBA que la desbloquee (ALTER USER … ACCOUNT UNLOCK) y revisa por qué se bloqueó (intentos fallidos con una contraseña antigua). |
| `ORA-28001` | `ORA-28001` | La contraseña de Oracle ha caducado. | Cámbiala en Oracle y actualiza la credencial. |
| `ORA-01045` | `ORA-01045` | El usuario no tiene permiso para iniciar sesión. | Concede CREATE SESSION al usuario. |
| `ORA-01435` | `ORA-01435` | El esquema por defecto no existe. | Revisa el esquema por defecto de la conexión (en Oracle, el nombre del usuario propietario, normalmente en mayúsculas). |
| `DPY-3001` | `DPY-3001` | El servidor exige el cifrado nativo de Oracle (Native Network Encryption), que el driver en modo thin no admite. | Usa TLS (TCPS) en el servidor o pide al DBA que no exija SQLNET.ENCRYPTION_SERVER. |
| `DPY-3015` | `DPY-3015` | La contraseña del usuario solo tiene el verificador antiguo (10G), que el modo thin no admite. | Cambia la contraseña del usuario en Oracle para que se genere un verificador nuevo. |
| `DPY-3010` | `DPY-3010` | La versión de Oracle no es compatible con el driver en modo thin (requiere 12.1 o superior). | Actualiza la base de datos o usa otra con una versión admitida. |
| `ORA-00942` | `ORA-00942` | La tabla o vista no existe o el usuario no tiene permiso para verla. | Revisa el nombre (y su esquema) y concede SELECT sobre ella al usuario de la conexión. |
| `ORA-01031` | `ORA-01031` | Privilegios insuficientes. | Concede al usuario de la conexión los permisos de lectura necesarios. |
| `ORA-12541` | `ORA-12541\|DPY-6005.*Connection refused` | No hay ningún listener de Oracle en ese host y puerto. | Revisa el host y el puerto (1521 por defecto, 2484 habitual con TCPS). Recuerda que la aplicación se ejecuta en un contenedor: «localhost» es el propio contenedor (para el equipo anfitrión usa host.docker.internal). |
| `DPY-4011` | `DPY-4011` | El servidor cerró la conexión durante la negociación. | Suele deberse a TLS mal configurado (TCPS contra un puerto sin TLS o al revés), a que el servidor exige cifrado nativo de Oracle o a un cortafuegos que corta la conexión. |

### PostgreSQL

| Código | Mensaje | Causa | Qué revisar |
|---|---|---|---|
| `pg_hba.conf` | `no pg_hba\.conf entry` | El servidor PostgreSQL no admite conexiones desde esta IP con ese usuario o base de datos (o sin TLS). | Pide que se añada una entrada en pg_hba.conf para la IP de la aplicación; si la entrada es «hostssl», activa TLS en el servidor. |
| `28P01` | `password authentication failed\|28P01` | Usuario o contraseña incorrectos. | Revisa la credencial. |
| `28000` | `role ".*" does not exist` | El usuario no existe en el servidor PostgreSQL. | Revisa el nombre de usuario de la credencial. |
| `3D000` | `database ".*" does not exist\|3D000` | La base de datos no existe. | Revisa el nombre de la base de datos del servidor. |
| `SSL` | `server does not support SSL` | El servidor PostgreSQL no tiene TLS activado. | Pon «Sin TLS» en el servidor o activa ssl en PostgreSQL. |
| `53300` | `too many connections\|53300` | El servidor PostgreSQL ha alcanzado el máximo de conexiones. | Baja la concurrencia de las conexiones o pide que se aumente max_connections. |
| `42501` | `permission denied\|42501` | Permiso denegado. | Concede al usuario de la conexión permisos de lectura (USAGE en el esquema y SELECT en las tablas). |

### MySQL / MariaDB

| Código | Mensaje | Causa | Qué revisar |
|---|---|---|---|
| `1130` | `\b1130\b\|is not allowed to connect` | El servidor no admite conexiones desde esta IP. | Crea el usuario para la IP de la aplicación (usuario@'ip') o para '%'. |
| `1045` | `\b1045\b\|Access denied for user` | Usuario o contraseña incorrectos, o el usuario no puede conectarse desde esta IP. | Revisa la credencial; en MySQL un usuario se define por nombre y host (usuario@host). |
| `1049` | `\b1049\b\|Unknown database` | La base de datos no existe. | Revisa el nombre de la base de datos del servidor o el esquema por defecto. |
| `1044` | `\b1044\b` | El usuario no tiene acceso a esa base de datos. | Concede permisos de lectura sobre la base de datos al usuario. |
| `caching_sha2` | `caching_sha2_password\|RSA public key` | El usuario usa caching_sha2_password y el servidor exige TLS para enviar la contraseña. | Activa TLS en el servidor de la conexión o cambia el plugin del usuario. |
| `1040` | `\b1040\b\|Too many connections` | El servidor ha alcanzado el máximo de conexiones. | Baja la concurrencia de las conexiones o pide que se aumente max_connections. |

### LDAP / Active Directory

| Código | Mensaje | Causa | Qué revisar |
|---|---|---|---|
| `AD-52e` | `data 52e` | Active Directory: contraseña incorrecta. | Revisa la contraseña. |
| `AD-525` | `data 525` | Active Directory: el usuario no existe. | Revisa el nombre de usuario o el DN. |
| `AD-530` | `data 530` | Active Directory: no se permite iniciar sesión a esta hora. | Revisa las horas de inicio de sesión de la cuenta. |
| `AD-531` | `data 531` | Active Directory: no se permite iniciar sesión desde este equipo. | Revisa las restricciones de estación de trabajo de la cuenta. |
| `AD-532` | `data 532` | Active Directory: la contraseña ha caducado. | Cambia la contraseña de la cuenta. |
| `AD-533` | `data 533` | Active Directory: la cuenta está deshabilitada. | Habilita la cuenta en el directorio. |
| `AD-701` | `data 701` | Active Directory: la cuenta ha caducado. | Amplía la fecha de caducidad de la cuenta. |
| `AD-773` | `data 773` | Active Directory: el usuario debe cambiar la contraseña. | Cambia la contraseña en el dominio antes de entrar. |
| `AD-775` | `data 775` | Active Directory: la cuenta está bloqueada. | Desbloquéala en el directorio. |
| `LDAP-49` | `invalidCredentials\|\b49\b` | Credenciales no válidas. | Revisa el DN y la contraseña (de la cuenta de servicio o del usuario). |
| `LDAP-32` | `noSuchObject\|\b32\b` | La base de búsqueda no existe en el directorio. | Revisa CM_LDAP__USER_SEARCH_BASE y CM_LDAP__GROUP_SEARCH_BASE (p. ej. OU=Usuarios,DC=empresa,DC=local). |
| `LDAP-8` | `strongerAuthRequired\|confidentiality required` | El directorio exige una conexión cifrada. | Usa ldaps:// o CM_LDAP__START_TLS=true. |

### Correo (SMTP)

| Código | Mensaje | Causa | Qué revisar |
|---|---|---|---|
| `CORREO-relay` | `relay(ing)? (access )?(denied\|not permitted)\|not permitted to relay\|5\.7\.1` | El servidor SMTP no reenvía a esa dirección. | El servidor solo entrega a sus propios dominios si no se inicia sesión: indica usuario y contraseña, o pide que permitan el reenvío desde la aplicación. |
| `CORREO-cerrada` | `Connection unexpectedly closed\|server not connected` | El servidor SMTP cierra la conexión sin responder. | Suele ser la seguridad equivocada para el puerto: 465 usa «tls» y 587 «starttls». |

### Red y TLS (todas las integraciones)

| Código | Mensaje | Causa | Qué revisar |
|---|---|---|---|
| `TLS-autofirmado` | `self[- ]signed certificate` | El servidor presenta un certificado autofirmado (o firmado por una CA propia). | Añade la CA en PEM (en el servidor o en /certs). Solo para pruebas: TLS sin verificar. |
| `TLS-CA` | `unable to get local issuer certificate\|unknown ca\|certificate verify failed` | El certificado del servidor lo firma una CA en la que no se confía. | Añade la CA que lo emite, en PEM, al servidor de la conexión o en la carpeta /certs. |
| `TLS-caducado` | `certificate has expired` | El certificado del servidor ha caducado. | Hay que renovarlo en el servidor. |
| `TLS-nombre` | `hostname mismatch\|doesn't match\|IP address mismatch` | El certificado no es para el nombre de host indicado. | Usa en «Host» el nombre que figura en el certificado (no la IP ni un alias). |
| `TLS-protocolo` | `wrong version number\|record layer failure\|unexpected eof\|packet length too long` | El servidor no habla TLS en ese puerto (o habla otro protocolo). | Revisa el puerto y el modo TLS del servidor. |
| `DNS` | `Name or service not known\|nodename nor servname\|Temporary failure in name resolution\|getaddrinfo failed\|No address associated` | No se resuelve el nombre del servidor. | Revisa el nombre. Desde el contenedor puede no verse el DNS interno (VPN, Docker Desktop): prueba con la IP. |
| `TCP-rechazada` | `Connection refused\|ECONNREFUSED\|\b111\b\|10061` | El servidor rechaza la conexión: no hay nada escuchando en ese puerto. | Revisa el host y el puerto, y que el servicio esté arrancado. Recuerda que la aplicación se ejecuta en un contenedor: «localhost» es el propio contenedor (para el equipo anfitrión usa host.docker.internal). |
| `TCP-tiempo` | `timed? ?out\|ETIMEDOUT\|10060` | El servidor no responde a tiempo. | Suele ser un cortafuegos o la VPN, que no dejan pasar el tráfico desde el contenedor. |
| `TCP-ruta` | `No route to host\|Network is unreachable\|EHOSTUNREACH\|ENETUNREACH` | No hay ruta de red hasta el servidor. | Revisa la red, la VPN y que el contenedor tenga acceso a esa red. |
