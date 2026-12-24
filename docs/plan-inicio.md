# Plan: una página de inicio útil (#121)

Análisis y plan de [#121](https://github.com/bbaixauli/cuadro-mando/issues/121). Este documento no
cambia nada de la aplicación. La issue pide:

1. Quitar los estados de la BBDD interna y de Redis, salvo quizá para quien administra.
2. Un resumen de los cuadros de mando y de las consultas del usuario: los más usados y los
   favoritos, para lo que hace falta poder marcar favoritos.
3. Para algunos roles, un resumen de las consultas planificadas ejecutadas.

**Progreso**: pendiente de decidir las preguntas del final.

## Estado actual

- **La página de inicio** (`pages/HomePage.tsx`) muestra un saludo fijo, la versión y dos tarjetas
  con el estado de la BBDD interna y de Redis (`/health/ready`). Lo ve todo el mundo, pero solo le
  sirve a quien administra, y la versión ya está en el pie de todas las páginas.
- **Quién ve qué**: `accessible_object_ids` da los cuadros y consultas que un usuario puede ver
  (propios, concedidos a sus roles o, para el superusuario, todos). Es lo que usan los listados
  de *Cuadros de mando* y *Consultas*. Los cuadros en borrador solo los ve quien los edita.
- **Uso**: la auditoría ya registra lo necesario para saber qué usa cada uno:
  - `dashboard.view`: cada vez que se abre un cuadro;
  - `query.run` (*Ejecutar ahora*) y `query.preview` (vista previa) en las consultas, y
    `dataset.download` en el dataset de cada consulta.

  La tabla tiene un índice por `(user_id, occurred_at)` y se conserva
  `CM_AUDIT__RETENTION_DAYS` días (365 por defecto).
- **Favoritos**: no existen.
- **Planificadas**: cada consulta tiene su planificación (`query_schedule`) y sus ejecuciones
  (`dataset_snapshot` con `trigger_type = schedule`), y desde #100 sus envíos y entregas. Solo se
  ven consulta a consulta, en la pestaña *Planificación*.
- **Estado del sistema** (*Administración*, permiso *Gestionar conexiones*) lo comprueba todo,
  incluidas las conexiones y los destinos: es demasiado lento y pesado para la página de inicio.

## Diseño

La página de inicio pasa a ser un **resumen personal**. Cada apartado solo aparece si tiene algo
que mostrar o si el usuario puede actuar sobre él.

```
┌───────────────────────────────────────────────────────────────────────┐
│ Hola, Ana                                [+ Nueva consulta] [+ Nuevo cuadro] │
├───────────────────────────────────────────────────────────────────────┤
│ ★ Favoritos                                                           │
│  [Cuadro] Ventas mensuales   [Cuadro] Padrón   [Consulta] Recibos…     │
├─────────────────────────────────┬─────────────────────────────────────┤
│ Cuadros más usados (90 días)    │ Consultas más usadas (90 días)      │
│  Ventas mensuales   23 veces    │  Recibos pendientes   12 veces      │
│  Padrón             9 veces     │  Altas del mes         4 veces      │
├─────────────────────────────────┴─────────────────────────────────────┤
│ Consultas planificadas                         2 con errores (7 días) │
│  Recibos pendientes  ✖ Error · hoy 06:00 · próxima mañana 06:00       │
│  Padrón semanal      ✔ 1.234 filas · lunes 07:00 · 2 envíos ✔         │
├───────────────────────────────────────────────────────────────────────┤
│ Sistema (solo administración)  ✔ BBDD ✔ Redis ✔ Workers ✔ Planificador│
│                                                  → Estado del sistema │
└───────────────────────────────────────────────────────────────────────┘
```

### Favoritos

- **Una estrella** en los listados de *Cuadros de mando* y *Consultas* y en la cabecera de cada
  cuadro y de cada consulta. Cada usuario tiene los suyos; no hace falta ningún permiso, solo poder
  ver el objeto.
- **En la página de inicio**, los favoritos en tarjetas, primero los cuadros. Los listados
  añaden un filtro *Solo favoritos*.
- **Datos**: una tabla nueva `user_favorite` (usuario, tipo de objeto, id, fecha), única por usuario
  y objeto. Al borrar un cuadro o una consulta se borran sus favoritos, como sus permisos. Si un
  usuario deja de poder ver un objeto, no se le muestra (se filtra con `accessible_object_ids`),
  pero la marca se conserva por si recupera el acceso.
- **API**: `GET /api/v1/favorites`, `PUT` y `DELETE /api/v1/favorites/{tipo}/{id}`. Los listados
  devuelven `favorite: true/false` en cada elemento.
- No se audita: es una preferencia personal, como el idioma.

### Más usados

- Se calculan **desde la auditoría** del propio usuario: aperturas de cada cuadro, y ejecuciones,
  vistas previas y descargas de cada consulta (las descargas se apuntan en su dataset), en los
  **últimos 90 días**. Se muestran los 6 con más
  usos que el usuario aún puede ver, con el número de veces y la última.
- Sin tablas nuevas ni contadores que mantener. La consulta usa el índice
  `(user_id, occurred_at)`.
- Si la auditoría se conserva menos de 90 días, se usa lo que haya. Un usuario nuevo ve en su
  lugar los cuadros publicados más recientes que puede ver, para no empezar con la página vacía.
- **API**: `GET /api/v1/me/home` devuelve en una sola llamada todo lo que necesita la página:
  favoritos, más usados, planificadas y, si procede, el estado.

### Consultas planificadas

- **Quién**: cada usuario ve las consultas planificadas que **puede editar** (propias o con
  permiso de edición), que son las que puede arreglar. El superusuario las ve todas. No hace falta
  un permiso nuevo.
- **Qué**: por consulta, la última ejecución planificada (estado, hora, filas o error), la próxima
  y, si tiene envíos, el estado de sus últimas entregas. Arriba, cuántas han fallado en los
  últimos 7 días. Las que fallan, primero. Se muestran como mucho 10, con un enlace a la consulta
  (pestaña *Planificación*).
- Si el usuario no tiene ninguna consulta planificada que pueda editar, el apartado no aparece.

### Estado del sistema

- Desaparece para quien no administra.
- Con *Gestionar conexiones* queda una línea compacta: BBDD interna, Redis, workers y planificador,
  con un enlace a *Estado del sistema*. Son las mismas comprobaciones ligeras de
  `/health/ready` más los latidos de los procesos, sin probar conexiones ni destinos, para que
  la página cargue rápido.

### Otros cambios

- **Saludo con el nombre** del usuario, y accesos para crear una consulta o un cuadro si tiene el
  permiso.
- **La versión se quita** de la página de inicio: ya está en el pie.
- Todo en el mismo estilo de la aplicación, con la apariencia de #96, y accesible: cada apartado con
  su encabezado, tablas con título y estrellas como botones con nombre («Añadir a favoritos:
  Ventas mensuales»).

## Pruebas

- **Backend**: favoritos (alta, baja, unicidad, borrado en cascada, objetos que ya no se pueden
  ver); más usados con eventos de auditoría de varios usuarios y fechas; planificadas solo de las
  consultas que se pueden editar; estado solo con *Gestionar conexiones*. En PostgreSQL y Oracle
  (la migración nueva).
- **Frontend**: la página con cada combinación de apartados (usuario nuevo, con favoritos, con
  planificadas, administración); la estrella en listados y cabeceras.
- **E2E**: marcar un cuadro como favorito y verlo en la página de inicio; la página de inicio de un
  usuario sin permisos de administración no muestra el estado. Con axe y una captura nueva para el
  manual.

## Fases

1. **Favoritos**: tabla, API, estrella en listados y cabeceras, filtro *Solo favoritos*.
2. **Página de inicio**: `GET /api/v1/me/home` (favoritos, más usados, planificadas y estado) y la
   página nueva. Manual de usuario y de administración. Cierra #121.

## Preguntas

1. **Estado para la administración**: ¿la línea compacta (BBDD, Redis, workers, planificador)
   solo con *Gestionar conexiones*, o quitarlo del todo y dejar solo *Estado del sistema*?
2. **Favoritos de qué**: ¿solo cuadros y consultas, o también tablas internas y datos combinados?
3. **Más usados**: ¿desde la auditoría de los últimos 90 días, o mejor *usados recientemente* (los
   últimos abiertos, sin contar veces)?
4. **Planificadas**: ¿cada uno las que puede editar, o hace falta un permiso para verlas todas (por
   ejemplo, para quien supervisa los procesos)?
5. **Destacados**: ¿hace falta que la administración pueda destacar cuadros para todos o para un rol
   (por ejemplo, el cuadro de la Dirección), además de los favoritos de cada uno?
6. **Texto de bienvenida**: ¿configurable en *Apariencia* (por ejemplo, avisos o enlaces de la
   organización), o basta con el saludo?

## Decisiones

Pendientes.
