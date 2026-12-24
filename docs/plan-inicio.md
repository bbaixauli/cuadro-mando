# Plan: una página de inicio útil (#121)

Análisis y plan de [#121](https://github.com/bbaixauli/cuadro-mando/issues/121). Este documento no
cambia nada de la aplicación. La issue pide:

1. Quitar los estados de la BBDD interna y de Redis, salvo quizá para quien administra.
2. Un resumen de los cuadros de mando y de las consultas del usuario: los más usados y los
   favoritos, para lo que hace falta poder marcar favoritos.
3. Para algunos roles, un resumen de las consultas planificadas ejecutadas.

**Progreso**: hecho. Las tres fases (favoritos, página de inicio, destacados y bienvenida) están
implementadas; ver los cambios de diseño en cada apartado.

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
┌──────────────────────────────────────────────────────────────────────────┐
│ Hola, Ana                              [+ Nueva consulta] [+ Nuevo cuadro] │
│ Texto de bienvenida de la organización (Apariencia), con sus enlaces       │
├──────────────────────────────────────────────────────────────────────────┤
│ Destacados                                                               │
│  [Cuadro] Cuadro de la Dirección   [Cuadro] Padrón                       │
├──────────────────────────────────────────────────────────────────────────┤
│ ★ Favoritos                                                              │
│  [Cuadro] Ventas mensuales  [Consulta] Recibos…  [Tabla] Calles          │
├──────────────────────────────────────────────────────────────────────────┤
│ Usados recientemente                                                     │
│  [Cuadro] Ventas mensuales        hoy 09:12                              │
│  [Consulta] Recibos pendientes    ayer 17:40                             │
├──────────────────────────────────────────────────────────────────────────┤
│ Consultas planificadas                          2 con errores (7 días)   │
│  Recibos pendientes  ✖ Error · hoy 06:00 · próxima mañana 06:00          │
│  Padrón semanal      ✔ 1.234 filas · lunes 07:00 · 2 envíos ✔            │
├──────────────────────────────────────────────────────────────────────────┤
│ Sistema  ✔ BBDD  ✔ Redis  ✔ Workers  ✔ Planificador   → Estado del sistema │
└──────────────────────────────────────────────────────────────────────────┘
```

### Favoritos

- **De cuatro tipos de objeto**: cuadros de mando, consultas, tablas internas y datos combinados.
- **Una estrella** en los listados de *Cuadros de mando*, *Consultas*, *Tablas* y *Datos
  combinados* y en la cabecera de cada objeto. Cada usuario tiene los suyos; no hace falta ningún
  permiso, solo poder ver el objeto.
- **En la página de inicio**, los favoritos en tarjetas, agrupados por tipo (primero los cuadros).
  Los listados añaden un filtro *Solo favoritos*.
- **Datos**: una tabla nueva `user_favorite` (usuario, tipo de objeto, id, fecha), única por usuario
  y objeto. Al borrar un objeto se borran sus favoritos, como sus permisos. Si un usuario deja de
  poder verlo, no se le muestra (se filtra con `accessible_object_ids`), pero la marca se conserva
  por si recupera el acceso.
- **API**: `GET /api/v1/favorites`, `PUT` y `DELETE /api/v1/favorites/{tipo}/{id}`. Los listados
  no cambian: la estrella y el filtro usan la lista de favoritos, que se pide una vez.
- No se audita: es una preferencia personal, como el idioma.

### Usados recientemente

- Los **últimos 8 objetos distintos** que ha usado el usuario, del más reciente al más antiguo, con
  la fecha del último uso y sin contar veces.
- Se calculan **desde la auditoría** del propio usuario, sin tablas nuevas ni contadores: aperturas
  de cuadros (`dashboard.view`), ejecuciones y vistas previas de consultas (`query.run`,
  `query.preview`) y descargas de datasets (`dataset.download`), que se atribuyen a su consulta,
  tabla o dato combinado. La consulta usa el índice `(user_id, occurred_at)` y mira solo los
  últimos 90 días, para que sea rápida aunque la auditoría sea grande.
- Solo los objetos que el usuario aún puede ver. Un usuario sin actividad ve en su lugar los
  cuadros publicados más recientes que puede ver, para no empezar con la página vacía.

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

- **Permiso nuevo** `system.status` (*Ver el estado del sistema en el inicio*). Quien lo tiene ve
  una línea compacta: BBDD interna, Redis, workers y planificador. Son las comprobaciones ligeras
  de `/health/ready` más los latidos de los procesos (`jobs/heartbeat.py`), sin probar conexiones
  ni destinos, para que la página cargue rápido.
- Quien además tiene *Gestionar conexiones* ve el enlace a *Estado del sistema*, que no cambia.
- Sin el permiso, el apartado no aparece. La migración no concede el permiso a ningún rol: el
  superusuario lo tiene siempre y lo asigna a quien haga falta.

### Destacados

- **Quién los elige**: quien tiene *Configurar la apariencia*, en *Administración → Apariencia*,
  en una pestaña nueva *Página de inicio*.
- **Qué**: cuadros, consultas, tablas o datos combinados (los mismos tipos que los favoritos), cada
  uno **para todos o para uno o varios roles**, en el orden que se elija.
- **Quién los ve**: quien tenga alguno de esos roles (o todos, si es para todos) y además pueda ver
  el objeto. Destacar no concede permisos: si alguien no puede verlo, no le aparece. Al guardar, la
  pantalla avisa si algún rol elegido no tiene permiso para ver el objeto.
- **Datos**: una tabla nueva `home_featured` (tipo de objeto, id, rol o vacío para todos,
  posición). Al borrar el objeto o el rol se borran sus filas.
- **Auditoría**: los cambios se auditan como el resto de la apariencia (`appearance.update`, con
  `section: home`).

### Texto de bienvenida

- En la misma pestaña *Página de inicio* de *Apariencia*: un **texto** (hasta 2.000 caracteres,
  con saltos de párrafo; sin HTML) y hasta **6 enlaces** (texto y URL, con las mismas reglas que
  los enlaces del pie).
- Se muestra bajo el saludo, a todos los usuarios. Vacío, no aparece nada.
- **Cambio en la implementación**: se guarda aparte de la apariencia (`app_config` `home.welcome`,
  con `GET`/`PUT /api/v1/home-settings`, junto con los destacados), no dentro de ella. Así no sale
  nunca en la apariencia pública (la que lee la pantalla de acceso sin sesión) y tampoco se
  exporta con ella, igual que los destacados, que apuntan a objetos de esta instalación.

### Otros cambios

- **Saludo con el nombre** del usuario, y accesos para crear una consulta o un cuadro si tiene el
  permiso.
- **La versión se quita** de la página de inicio: ya está en el pie.
- **API**: `GET /api/v1/me/home` devuelve en una sola llamada todo lo que necesita la página:
  bienvenida, destacados, favoritos, usados recientemente, planificadas y, si procede, el estado.
- Todo en el mismo estilo de la aplicación, con la apariencia de #96, y accesible: cada apartado con
  su encabezado, tablas con título y estrellas como botones con nombre («Añadir a favoritos:
  Ventas mensuales»).

## Pruebas

- **Backend**:
  - favoritos de los cuatro tipos (alta, baja, unicidad, borrado en cascada, objetos que ya no se
    pueden ver);
  - usados recientemente con eventos de auditoría de varios usuarios, tipos y fechas, y descargas
    atribuidas a su objeto;
  - planificadas solo de las consultas que se pueden editar;
  - estado solo con `system.status`;
  - destacados por rol y para todos, filtrados por lo que el usuario puede ver;
  - el texto de bienvenida fuera de la apariencia pública.

  En PostgreSQL y Oracle (las migraciones nuevas).
- **Frontend**: la página con cada combinación de apartados (usuario nuevo, con favoritos, con
  planificadas, con destacados y bienvenida, con el estado); la estrella en listados y cabeceras; la
  pestaña *Página de inicio* de *Apariencia*.
- **E2E**: marcar un cuadro como favorito y verlo en la página de inicio; destacar un cuadro para un
  rol y verlo con un usuario de ese rol; la página de inicio de un usuario sin `system.status` no
  muestra el estado. Con axe y capturas nuevas para los manuales.

## Fases

1. **Favoritos**: tabla, API, estrella en los cuatro listados y en las cabeceras, filtro *Solo
   favoritos*. Manual de usuario.
2. **Página de inicio**: permiso `system.status`, `GET /api/v1/me/home` (favoritos, usados
   recientemente, planificadas y estado) y la página nueva. Manuales de usuario y de
   administración.
3. **Destacados y bienvenida**: tabla `home_featured`, pestaña *Página de inicio* en *Apariencia* y
   los dos apartados en la página de inicio. Manual de administración. Cierra #121.

## Decisiones

Respuestas del 24 de diciembre de 2026 a las preguntas del análisis:

1. **Estado para la administración**: línea compacta, pero con un **permiso nuevo**
   (`system.status`) en lugar de *Gestionar conexiones*.
2. **Favoritos**: también de **tablas internas y datos combinados**, además de cuadros y consultas.
3. **Más usados**: mejor **usados recientemente** (últimos usados, sin contar veces).
4. **Planificadas**: cada uno las que **puede editar**.
5. **Destacados**: sí, la administración puede **destacar objetos para todos o para un rol**.
6. **Texto de bienvenida**: sí, **configurable** en *Apariencia*.
