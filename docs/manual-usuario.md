# Manual de usuario

Cómo se usa la aplicación: ver cuadros de mando, preparar consultas y cuadros, mantener tablas,
descargar datos y usar las funciones con LLM. Lo que puede hacer cada uno depende de los permisos
que le haya dado la administración (ver [manual de administración](manual-administracion.md)).

## Acceso

![Pantalla de acceso](img/login.png)

- Entra con tu **usuario y contraseña de la aplicación** o, si la instalación usa el directorio
  corporativo, con los **del dominio**: el usuario sin `DOMINIO\` delante.
- La primera vez que entras con una contraseña que te ha dado un administrador, la aplicación te
  pide cambiarla. También puedes cambiarla cuando quieras desde el menú de usuario (arriba a la
  derecha) → *Cambiar contraseña*. Las contraseñas del dominio se cambian en el dominio.
- La sesión se cierra tras 2 horas sin actividad y, en cualquier caso, a las 12 horas.
- Varios intentos fallidos seguidos bloquean la cuenta unos minutos.

### Inicio

![Inicio](img/inicio.png)

La página de inicio es un resumen para ti:

- **Bienvenida** y **Destacados**: el texto, los enlaces y los cuadros, consultas, tablas o datos
  combinados que la administración destaca para todos o para tu rol (solo los que puedes ver).
- **Favoritos**: lo que has marcado con la estrella (ver [Favoritos](#favoritos)).
- **Usados recientemente**: los últimos cuadros, consultas, tablas y datos combinados que has
  abierto, ejecutado o descargado. Si aún no has usado nada, en su lugar salen los últimos cuadros
  publicados que puedes ver.
- **Consultas planificadas**: las que puedes editar, con su última ejecución (y el error, si
  falló), la próxima y el resultado de sus envíos. Las que fallan, primero; arriba, cuántas han
  tenido errores en los últimos 7 días. El nombre lleva a la pestaña *Planificación* de la
  consulta. Si no puedes editar ninguna consulta planificada, este apartado no sale.
- **Sistema**: solo si la administración te ha dado el permiso, el estado de la BBDD interna,
  Redis, los workers y el planificador.

Los botones de arriba crean una consulta o un cuadro de mando, si tienes permiso.

El **menú lateral** muestra solo lo que puedes usar: *Cuadros de mando*, *Consultas*, *Tablas* y,
si administras, *Administración*. En el menú de usuario están también *Mis exportaciones* y
*Tokens de API*.

La aplicación se puede usar solo con el teclado. *Tab* recorre los elementos y el foco se ve
siempre. Al pulsar *Tab* al entrar, el primer elemento es **Saltar al contenido principal**. Se
sigue en modo claro u oscuro según la configuración del sistema. Los campos obligatorios llevan
«(obligatorio)» en la etiqueta.

### Favoritos

Marca con la **estrella** los cuadros de mando, consultas, tablas y datos combinados que más uses:
está junto al nombre en cada listado y en la cabecera de cada uno. Vuelve a pulsarla para quitarlo.
Cada persona tiene sus propios favoritos. En los listados, **Solo favoritos** deja solo los
marcados.

Si dejas de tener acceso a un favorito, deja de aparecer; si lo recuperas, vuelve a estar marcado.

## Cuadros de mando

*Cuadros de mando* lista los que puedes ver. Un cuadro reúne indicadores, gráficos y tablas sobre
uno o varios conjuntos de datos, con filtros comunes.

![Cuadro de mando](img/cuadro.png)

- **Filtros**: la barra superior tiene un control por filtro: periodo (atajos como «Este mes» o
  fechas desde/hasta), lista de valores con búsqueda y selección múltiple, o rango numérico.
  *Restablecer* vuelve a los valores iniciales.
- **Compartir lo que ves**: los filtros elegidos quedan en la dirección de la página; quien abra
  ese enlace verá lo mismo (con sus propios permisos).
- **Fecha de los datos**: debajo del título. Los cuadros muestran el último resultado de cada
  consulta, que se actualiza según su planificación, no en el momento.
- **Actualizar** vuelve a pedir los datos; la **actualización automática** (cada 1, 5, 15 o 60
  minutos) y la **pantalla completa** sirven para pantallas murales.
- **Ver como tabla**: cada gráfico se puede ver como tabla, con las cifras exactas.
- **Descargar** los datos de un componente (CSV, Excel o JSON), con los filtros aplicados, si
  tienes permiso de descarga.
- **Analizar con LLM** (si está disponible): ver [Funciones con LLM](#funciones-con-llm).

Cada persona ve los datos que le corresponden: si la consulta tiene seguridad de fila, dos personas
pueden ver cifras distintas en el mismo cuadro.

### Crear y editar un cuadro

Con permiso para crear cuadros, *Nuevo cuadro de mando* (o *Con el asistente*, si está el LLM)
crea uno vacío y abre el editor.

![Editor de cuadros de mando](img/editor-cuadro.png)

- **Componentes**: indicador (KPI), línea, barras, área, tarta, tabla, tabla dinámica y texto. Se
  colocan en una rejilla: se arrastran por el asa y se redimensionan por la esquina.
- El **panel lateral** configura el componente seleccionado: título, datos (dimensiones y
  medidas: suma, media, recuento…), formato, orden, límite y opciones (apilado, horizontal,
  anillo…). La vista previa se actualiza al momento.
- **Filtros**: añade los filtros comunes y elige a qué columna de cada componente se aplican.
- **Deshacer y rehacer** (Ctrl+Z, Ctrl+Mayús+Z) y **guardar** (Ctrl+S). Si otra persona ha
  guardado mientras editabas, la aplicación te deja elegir entre su versión y la tuya.
- **Borrador y publicación**: lo que guardas es un borrador. Quien solo puede ver el cuadro ve la
  **última versión publicada**; *Publicar* hace visibles los cambios.
- *Duplicar* crea una copia; *Compartir* decide qué roles lo ven o lo editan. Quien lo ve necesita
  además permiso para ver sus datos.

## Consultas

Una consulta es una sentencia SQL de **solo lectura** sobre una conexión a una base de datos. Su
resultado se guarda y alimenta cuadros de mando, descargas y la API. Las crea quien tiene permiso
para crear consultas.

![Editor de consultas](img/consulta.png)

- **SQL**: el editor colorea la sintaxis y autocompleta tablas y columnas. El **explorador de
  esquema** de la derecha muestra las tablas de la conexión; un clic inserta el nombre.
- Solo se admite una sentencia `SELECT` (o `WITH … SELECT`). *Validar* comprueba la sintaxis y
  los parámetros.
- **Parámetros**: escribe `:nombre` en el SQL (p. ej. `WHERE fecha >= :desde`) y defínelo en la
  pestaña *Parámetros*: tipo, si es obligatorio, valor por defecto y valores permitidos (una lista
  o una tabla interna). Los valores nunca se pegan en el SQL: se envían aparte, así que no hay
  riesgo de inyección.
- **Vista previa**: ejecuta la consulta con los valores que indiques y muestra las primeras filas.
  Rellena también la pestaña *Columnas*, donde se pone a cada columna su etiqueta y su formato
  (euros, porcentaje, fecha…), que usarán los cuadros y las descargas.
- **Asistente** (si está el LLM): ver [Funciones con LLM](#funciones-con-llm).
- **Guardar** y **Compartir** con los roles que deban verla, ejecutarla o descargarla.

### Consultas sobre fuentes REST

Si la conexión es un **servicio REST**, la consulta no es SQL sino la **petición** en JSON: qué ruta
se pide y cómo se convierte la respuesta en una tabla. Al elegir la conexión el editor se rellena
con una plantilla, y a la derecha hay una ayuda en lugar del explorador de esquema.

![Consulta sobre una fuente REST](img/fuente-rest.png)

```json
{
  "path": "ventas",
  "query": { "anio": "{anio}" },
  "records_path": "data",
  "pagination": { "type": "page", "size_param": "size", "page_size": 100 }
}
```

- `path`: ruta relativa a la URL base de la fuente; `method`: `GET` (por defecto) o `POST`, con
  `body`.
- `query` y `headers`: parámetros de la URL y cabeceras de esta consulta.
- `format`: `json` (por defecto), `csv` (con `csv_delimiter`) o `xlsx` (con `sheet`).
- `records_path`: dónde están los registros dentro del JSON, con puntos (`data.items`). Vacío, la
  respuesta debe ser una lista.
- `columns` (opcional): qué columnas extraer, cada una con `name`, `path` y `type` (`string`,
  `integer`, `number`, `boolean`, `date`, `datetime`). Sin ellas, cada clave es una columna, los
  objetos anidados se aplanan (`cliente_nombre`) y los tipos se deducen.
- `pagination`: `none`, `page` (`page_param`, `size_param`, `page_size`), `offset`
  (`offset_param`, `limit_param`), `cursor` (`cursor_param`, `cursor_path`), `next_url`
  (`next_url_path`) o `link_header`. Se piden páginas hasta que no hay más, hasta el límite de
  filas de la conexión o hasta `max_pages` (100); en estos dos casos el resultado sale cortado.
- **Parámetros**: se escriben `{nombre}` en la ruta, la URL, las cabeceras o el cuerpo, y se
  declaran en la pestaña *Parámetros* como en SQL. Una llave literal se escribe doble (`{{`).

*Validar* comprueba que la petición está bien escrita (una clave mal escrita es un error) y qué
parámetros usa. El asistente de SQL no está disponible para estas consultas.

### Ejecución y planificación

La vista previa no guarda nada. Para que los cuadros tengan datos, la consulta se **ejecuta**: la
aplicación la lanza en segundo plano y guarda el resultado.

![Planificación e historial](img/planificacion.png)

- **Planificación** (pestaña *Planificación*): frecuencia («Laborables a las 6:00», «Cada hora»…
  o una expresión cron), zona horaria, valores de los parámetros y reintentos si falla.
- **Ejecutar**: lanza la consulta ahora. Si tiene parámetros, pide sus valores, con los de la
  planificación ya puestos. Quien solo tiene permiso de ejecución puede lanzarla si la consulta
  admite **ejecución bajo demanda**, y no más de una vez cada cierto tiempo.
- **Retención de resultados**: por defecto se guardan los últimos resultados (la retención
  general). Quien edita puede conservar además el último de cada día, semana y mes, para poder
  consultar cómo estaban los datos en el pasado. Al aplicarla se borran los resultados que dejan de
  conservarse. Ver [Retención de resultados](manual-administracion.md#retención-de-resultados).
- **Historial de ejecuciones**: cada ejecución con su estado, quién o qué la lanzó, los valores,
  la duración, las filas, la versión de la consulta con que se hizo y por qué se conserva. Una ejecución en cola o en
  curso se puede cancelar. Si una falla, los cuadros siguen mostrando el último resultado correcto.

### Envíos de los resultados

El resultado de las ejecuciones **planificadas** se puede enviar **por correo** o dejar en una
**carpeta de red** o un **servidor FTP o SFTP**, o mandar a un **servicio web (REST)**, sin que
nadie lo descargue. Se configura en el apartado *Envíos* de la pestaña *Planificación*, con *Nuevo
envío* y el tipo. Hace falta poder editar la consulta y el permiso *Programar envíos*. Quien solo
puede editarla ve los envíos y sus entregas, pero no los cambia.

![Envíos de una consulta](img/envios.png)

- **Qué se envía**: el resultado completo de la ejecución planificada, con los valores de los
  parámetros de la planificación y las etiquetas y formatos de las columnas. Se puede elegir
  Excel, CSV (separado por punto y coma o por comas) o JSON, y comprimirlo en ZIP. *Ejecutar
  ahora* no envía nada.
- **Por correo, a quién**: *Para*, *Copia* y *Copia oculta*. La administración puede limitar los
  dominios a los que se envía.
- **A una carpeta de red o a un servidor FTP o SFTP, dónde**: uno de los **destinos** que define la
  administración (por ejemplo, la carpeta compartida de Contabilidad) y, si se quiere, una
  **subcarpeta** dentro de la suya, separada por `/`, que se crea si no existe:
  `ventas/{param.provincia}/{fecha:%Y}`. El fichero se escribe con la extensión `.part` y se
  renombra al terminar, para que quien lo recoge no lea uno a medias. Si ya hay uno con el mismo
  nombre, se sustituye.
- **Asunto, texto, nombre del fichero y subcarpeta**: admiten variables: `{consulta}`, `{fecha}` (o con
  formato, `{fecha:%Y%m%d}`), `{filas}` y el valor de cada parámetro, `{param.provincia}`. Por
  ejemplo, `ventas-{param.provincia}-{fecha:%Y%m%d}`. Sin nombre, el fichero se llama como en las
  descargas.
- **Ficheros grandes por correo**: hasta el tamaño máximo (10 MB por defecto) el fichero va adjunto. Si es
  mayor, el correo lleva un **enlace de descarga** que caduca a los días configurados (7 por
  defecto). **Cualquiera que tenga el enlace puede descargar el fichero**, sin iniciar sesión: no
  lo reenvíes. Desde el historial de entregas se puede **revocar** el enlace.
- **Sin filas**: el correo se envía igualmente, salvo que se marque *No enviar si el resultado no
  tiene filas*.
- **Avisar si la ejecución falla**: direcciones a las que avisar si la ejecución planificada falla
  después de los reintentos. Ese día no se envía nada más.
- **Entregas**: cada envío con su estado (*Entregado*, *Fallido*, *Omitido*…), el fichero, las
  filas, el tamaño y dónde ha quedado: adjunto, el enlace con sus descargas o la ruta en la carpeta.
  Si el servidor de correo o la carpeta no responden, la entrega se reintenta; si rechazan una
  dirección o la contraseña, no.
- **Reenviar** (con *Programar envíos*): repite una entrega terminada con el mismo resultado, sin
  volver a ejecutar la consulta; por ejemplo, cuando el servidor de destino ya vuelve a funcionar.
- **A un servicio REST**: se elige el destino y nada más; cómo se envía lo define la
  administración en el destino. No tiene subcarpeta.

### Versiones

Cada vez que se guarda un cambio en el nombre, la descripción, la conexión, el SQL, los parámetros
o las columnas, se crea una **versión** nueva. Cambiar solo la ejecución bajo demanda o la
planificación no crea versión.

![Historial de versiones](img/historial.png)

- La pestaña **Historial** lista las versiones con su fecha, quién la guardó y qué cambió.
- Al elegir una, se ven sus diferencias con la anterior, o con la que elijas en *Respecto a*: las
  líneas quitadas en rojo y las añadidas en verde.
- **Restaurar** (para quien edita) crea una versión nueva con la definición elegida; el historial
  no se reescribe y se puede volver a la versión actual. El SQL se valida otra vez. Si la conexión
  de esa versión ya no existe, no se puede restaurar.

### Datos y seguridad

- La pestaña **Datos** muestra las primeras filas del último resultado y permite descargarlo. Si
  se conservan resultados anteriores (ver *Retención de resultados*), el selector *Resultado*
  permite ver y descargar uno de ellos, por ejemplo el cierre del mes pasado. Los cuadros de mando
  muestran siempre el último.
- La pestaña **Seguridad** (para quien edita) limita qué filas ve cada usuario y si los datos
  pueden enviarse al LLM. Ver
  [Seguridad de los datos](manual-administracion.md#seguridad-de-los-datos).

## Tablas internas

Datos que se mantienen desde la propia aplicación: catálogos, objetivos, festivos, el mapeo de
delegados y provincias… Se usan como cualquier otro conjunto de datos (en cuadros, descargas y la
API), en las listas de valores de los parámetros y en las reglas de seguridad.

![Tabla interna](img/tabla.png)

- *Tablas → Nueva tabla*: columnas con su tipo (texto, entero, número, sí/no, fecha, fecha y hora)
  y una **clave** que identifica cada fila.
- **Filas**: se editan en la propia rejilla; la aplicación valida el tipo y que la clave no se
  repita. Admite formatos habituales (`1,5`, `1.234`, `31/12/2026`, `sí`).
- **Importar** un CSV o un Excel: la primera fila son los nombres o las etiquetas de las columnas.
  Se puede añadir, actualizar por la clave o sustituir todo. Si alguna fila tiene un error, no se
  importa nada y se indica la línea y el problema.
- Cambiar la definición convierte las filas existentes; si alguna no encaja, no se cambia nada.

## Datos combinados

Cruzan los datos de varias consultas o tablas internas, aunque vengan de bases de datos distintas:
por ejemplo, las ventas de una consulta con la comunidad autónoma de cada provincia de una tabla
interna. Se usan como cualquier otro conjunto de datos en los cuadros de mando, las descargas y la
API.

![Dataset combinado](img/combinado.png)

- *Datos combinados → Nuevo dataset combinado* (hace falta poder crear consultas):
  1. Elige los **datos base** y los que se cruzan con ellos (hasta 6). Cada uno tiene un *alias*
     corto, que se propone a partir de su nombre.
  2. Para cada cruce, indica **cuándo coinciden** las filas (columna de un dato anterior = columna
     de este) y el tipo: *Todas las filas anteriores* (las que no coinciden quedan con las columnas
     de este vacías) o *Solo las que coinciden*.
  3. Marca las **columnas** del resultado y, si quieres, cámbiales el nombre. Las que se llaman
     igual que otra ya incluida llevan el alias delante.
  4. *Vista previa* muestra las primeras filas sin guardar.
- **No se guarda una copia**: cada vez que se consulta se cruzan los últimos datos de cada consulta
  o tabla, así que se actualiza cuando se actualizan ellas. Por eso no tiene resultados anteriores.
- **Seguridad**: cada consulta o tabla aplica su seguridad de datos antes del cruce, con la tuya.
  Para verlo hace falta que te lo compartan *y* poder ver todos los datos que cruza. Si alguno exige
  ver solo datos agregados, el combinado también.
- No se puede borrar una consulta o tabla mientras la use un dataset combinado.

## Descargas

- Desde la pestaña *Datos* de una consulta, tabla o dataset combinado, o desde un componente de un cuadro: **CSV**
  (separado por comas o por `;`), **Excel** (con formatos y autofiltro) o **JSON**.
- Las descargas grandes las prepara el servidor: la aplicación avisa cuando están listas y quedan
  en *Mis exportaciones* durante 24 horas.
- Solo se descarga lo que puedes ver, con tu seguridad de datos aplicada.

## Funciones con LLM

Si la instalación tiene un modelo de lenguaje configurado, aparecen estas funciones. Cada una indica
**qué datos se envían** antes de usarla, y todas quedan registradas.

- **Asistente de consultas** (botón *Asistente* del editor de consultas): describe qué necesitas
  («ventas por provincia del último mes») y elige las tablas de contexto. Propone una consulta con
  su explicación, que puedes usar, validar y probar antes de guardar. Nunca se ejecuta sola. Solo se
  envía la estructura de las tablas (y, si el modelo es local, algunos valores de ejemplo).
- **Asistente de cuadros de mando** (*Cuadros de mando → Con el asistente*): describe el cuadro y
  elige los datos; crea un borrador que revisas en el editor antes de publicarlo.
- **Análisis de datos** (*Analizar con LLM*, en los datos de una consulta o tabla y en los cuadros):
  resume y comenta los datos, con una pregunta opcional. Solo está disponible si el responsable de
  los datos lo ha permitido, y se envía únicamente lo que tú puedes ver, sin las columnas
  enmascaradas.

![Análisis con LLM](img/analisis-llm.png)

El LLM puede equivocarse: revisa siempre lo que propone.

## Tokens de API

Para que otra aplicación (una hoja de cálculo, un script, un ERP) descargue datos o cargue tablas en
tu nombre: menú de usuario → *Tokens de API* → *Nuevo token*.

![Tokens de API](img/tokens.png)

- Elige un nombre, los **ámbitos** (*Lectura* para descargar, *Carga* para cargar tablas) y la
  caducidad.
- El valor se muestra **una sola vez**: cópialo y guárdalo como una contraseña. Si se pierde o se
  filtra, revócalo y crea otro.
- El token tiene tus permisos y deja de valer si lo revocas o caduca.

Cómo usarlo: [guía de la API](api.md).

## Preguntas frecuentes

**No veo un cuadro de mando que me han dicho que existe.** Puede que no esté compartido con tu
rol, o que aún no esté publicado. Pídeselo a quien lo mantiene.

**Veo el cuadro, pero un componente dice que no tengo permiso.** Ver un cuadro no da acceso a sus
datos: también necesitas permiso para ver la consulta o tabla de la que salen.

**Los datos no están al día.** Los cuadros muestran el último resultado de cada consulta (la fecha
aparece bajo el título). Mira su planificación o pide que la ejecuten.

**Alguien ha cambiado la consulta y ahora salen otras cifras.** En la pestaña *Historial* se ve
qué cambió, quién y cuándo; el historial de ejecuciones indica con qué versión se obtuvo cada
resultado. Quien edita la consulta puede restaurar la versión anterior.

**Mis cifras no coinciden con las de un compañero.** Si la consulta tiene seguridad de fila, cada
uno ve solo sus filas.

**«Solo puedes ver estos datos agregados».** Tu rol tiene una regla de agregación: puedes ver
totales y agrupaciones en los cuadros, pero no el detalle fila a fila.

**No puedo entrar con mi usuario del dominio.** Comprueba que lo escribes sin `DOMINIO\` y que tu
contraseña del dominio no ha caducado. Si sigue sin funcionar, la administración puede comprobarlo
con *Probar LDAP*.

**La descarga dice que es grande y que me avisará.** Se está preparando en el servidor; la tendrás
en *Mis exportaciones*.
