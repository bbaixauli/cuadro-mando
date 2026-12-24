# Plan: apariencia configurable y manual de estilos (#96)

Análisis y plan de [#96](https://github.com/bbaixauli/cuadro-mando/issues/96). Este documento no
cambia nada de la aplicación. La issue pide cuatro cosas:

1. Revisar los estilos para cumplir el *Manual de estilos para aplicaciones internas* del
   Ayuntamiento de Valladolid (adjunto a la issue; en adelante, «el manual»).
2. Una página de administración para configurar colores, tipos de letra e imágenes (sobre todo el
   logo).
3. Una configuración por defecto genérica, parecida a la actual.
4. Indicar los valores para el Ayuntamiento de Valladolid.

El producto sigue siendo genérico. Nada del Ayuntamiento va en el código: sus valores son una
configuración que se carga desde la administración (ver
[Valores para el Ayuntamiento de Valladolid](#valores-para-el-ayuntamiento-de-valladolid)).

**Hecho** en tres PR (#117, #118 y la de la pantalla). El uso está en el
[manual de administración](manual-administracion.md#apariencia). El «Estado actual» de abajo
describe la aplicación antes de #96.

## Estado actual

- **Tema**: `frontend/src/app/theme.ts` solo fija `primaryColor: 'blue'`, `defaultRadius: 'md'` y
  la fuente del sistema. Lo demás son los valores por defecto de Mantine 9. El modo de color es
  `auto` (claro u oscuro según el sistema).
- **Identidad**: el nombre «Cuadro de mando» y el subtítulo salen de i18n. No hay logo. El
  favicon es un SVG fijo en `frontend/public/` y el `<title>` es siempre el mismo.
- **Gráficos**: paleta categórica propia, validada con daltonismo, en claro y oscuro
  (`frontend/src/charts/palette.ts`).
- **Configuración en BBDD**: existe la tabla `app_config` (nombre → valor JSON), pero aún no se usa.
  Hoy toda la configuración son variables `CM_*`.

### Incumplimientos de accesibilidad (WCAG 2.1 AA) ya presentes

El manual exige WCAG 2.1 AA (RD 1112/2018). Varios valores por defecto de Mantine **no lo cumplen**
y afectan a cualquier instalación, sea o no del Ayuntamiento. Contrastes calculados con la fórmula de
WCAG 2.1:

| Elemento | Colores | Contraste | Mínimo |
| --- | --- | --- | --- |
| Texto blanco del botón principal | #FFFFFF sobre blue-6 #228BE6 | 3,56:1 | 4,5:1 |
| Enlaces (`Anchor`) | blue-6 #228BE6 sobre blanco | 3,56:1 | 4,5:1 |
| Texto secundario (`c="dimmed"`, en casi todas las pantallas) | gray-6 #868E96 sobre blanco | 3,32:1 | 4,5:1 |
| Borde de los campos | gray-4 #CED4DA sobre blanco | 1,49:1 | 3:1 |
| Botón rojo (borrar) | #FFFFFF sobre red-6 #FA5252 | 3,28:1 | 4,5:1 |
| Borde de los campos en oscuro | dark-4 #424242 sobre #242424 | 1,54:1 | 3:1 |

Más diferencias con el manual (sección del manual entre paréntesis):

- La cabecera tiene un `<h1>` con el nombre de la aplicación, y el título de cada página es un
  `<h2>`. Debe haber un único `<h1>` igual al título de la página (4.1).
- No hay enlace «Saltar al contenido principal» (4.1, WCAG 2.4.1) ni pie con versión, unidad
  responsable, declaración de accesibilidad y soporte (4.1).
- El `<title>` no cambia por página. El patrón es «Página – Aplicación – Organización» (4.1,
  WCAG 2.4.2).
- El foco usa el anillo por defecto de Mantine, no uno de 2 px con separación y color propio (3.1,
  WCAG 2.4.7).
- Las notificaciones se cierran a los 4 s; el mínimo es 6 s (4.6).
- Los botones miden 36 px; el mínimo es 40 px (4.3). El radio es 8 px en todo; el manual pide 4 px
  en controles y 8 px en tarjetas y diálogos (3.4).
- Los obligatorios se marcan solo con asterisco; el manual pide «(obligatorio)» (4.4).
- Las animaciones no respetan `prefers-reduced-motion` (`respectReducedMotion` está desactivado)
  (8.2).
- El menú activo es un fondo azul claro, sin la barra lateral de 4 px del manual (4.2).
  `aria-current="page"` ya lo pone el `NavLink` de React Router.
- No hay comprobación automática de accesibilidad (axe-core) en las pruebas E2E (5.4, 8.6).
- La pantalla de acceso no recuerda que el sistema es de uso exclusivo y que la actividad queda
  registrada (6.1).

## Diseño

### Qué se configura

Una configuración, **Apariencia**, con estos grupos:

| Grupo | Campos |
| --- | --- |
| Identidad | Nombre de la aplicación, subtítulo, organización (para el `<title>`), logo para fondo claro, logo para fondo oscuro o en negativo, favicon |
| Colores | Los tokens de la tabla siguiente, en claro y en oscuro |
| Tipografía | Pila de fuentes del texto y pila monoespaciada (código y SQL) |
| Forma | Radio de controles y radio de tarjetas y diálogos |
| Cabecera | *Clara* (como ahora) o *De color* (fondo de marca, texto y logo en negativo) |
| Modo oscuro | *Según el sistema* (como ahora), *Solo claro* |
| Pie y avisos | Unidad responsable, enlace a la declaración de accesibilidad, texto y enlace de soporte, aviso de la pantalla de acceso |

Tokens de color (los mismos nombres que el manual, para que sea fácil comprobarlo):

| Token | Uso | Por defecto (claro) | Por defecto (oscuro) |
| --- | --- | --- | --- |
| `marca` | Cabecera de color, botón principal, elementos activos | #1971C2 (5,02:1) | #4DABF7 (6,27:1) |
| `marca-oscuro` | Hover del botón principal | #1864AB | #74C0FC |
| `enlace` | Enlaces | #1864AB (6,09:1) | #74C0FC (7,90:1) |
| `marca-suave` | Menú activo, fila seleccionada | #E7F5FF | #1C3A55 |
| `texto` | Texto principal | #212529 (15,43:1) | #E9ECEF (13,09:1) |
| `texto-secundario` | Ayudas y metadatos (`dimmed`) | #5C636A (6,09:1) | #A6A7AB (6,46:1) |
| `borde-control` | Borde de campos y casillas | #868E96 (3,32:1) | #6B7078 (3,11:1) |
| `fondo` | Fondo de página | #FFFFFF | #242424 |
| `fondo-alt` | Paneles y cabecera de tabla | #F8F9FA | #2E2E2E |
| `foco` | Anillo de foco | #005FCC (5,98:1) | #74C0FC (7,90:1) |
| `error` | Errores y botón de borrar | #B3261E (6,54:1) | #FF8787 (6,70:1) |
| `exito` | Confirmaciones | #1E6B3A (6,52:1) | #69DB7C (8,89:1) |
| `aviso` | Advertencias | #8A5A00 (5,93:1) | #FFD43B (10,89:1) |
| `info` | Mensajes informativos | #0B5C8A (7,21:1) | #66D9E8 (9,35:1) |

Los valores por defecto son los azules y grises de ahora, oscurecidos lo justo para cumplir AA. El
cambio se nota poco: el azul de los botones pasa de blue-6 a blue-8 de Mantine. Los colores de
estado son los del manual, porque no son de marca y ya cumplen. Contrastes sobre el fondo de cada
modo. Los fondos oscuros son los de Mantine (dark-7 y dark-6), los mismos que antes de #96.

### Servidor

- **Almacenamiento**: la fila `appearance` de `app_config`, con un JSON validado con Pydantic
  (`extra="forbid"`, colores `#RRGGBB`). Si no existe, se usan los valores por defecto del código.
  Las imágenes van en filas propias (`appearance.logo_light`, `appearance.logo_dark`,
  `appearance.favicon`), con el contenido en base64 y el tipo:
  - SVG, PNG o WebP; hasta 256 KB;
  - el favicon, SVG o PNG.

  No hace falta migración de esquema, solo la del permiso nuevo.
- **API**:
  - `GET /api/v1/appearance` es **pública**, porque la pantalla de acceso también la necesita.
    Devuelve la configuración y una huella por imagen. Lleva `ETag` y `Cache-Control` corto.
  - `GET /api/v1/appearance/{logo_light|logo_dark|favicon}` sirve la imagen con su tipo,
    `X-Content-Type-Options: nosniff` y `Content-Security-Policy: default-src 'none'; style-src
    'unsafe-inline'`. La interfaz pinta el SVG con `<img>`, que no ejecuta scripts. Así un SVG
    malicioso no puede hacer nada aunque se abra directamente.
  - `PUT /api/v1/appearance` guarda la configuración, `PUT`/`DELETE …/{imagen}` cambia o quita una
    imagen y `DELETE /api/v1/appearance` restaura los valores por defecto.
  - Exportar e importar la configuración en JSON, imágenes incluidas, para copiarla entre
    instalaciones o cargar la del Ayuntamiento.
- **Validación de contraste en el servidor**:
  - Se rechaza con 422 y el par que falla:
    - el texto, el texto secundario y el enlace por debajo de 4,5:1 sobre `fondo` y `fondo-alt`;
    - el borde y el foco por debajo de 3:1;
    - el texto del botón principal (blanco o negro, el que más contraste dé) por debajo de 4,5:1
      sobre `marca`.
  - La pantalla avisa antes, mientras se edita.
- **Permiso** nuevo `appearance.manage` («Configurar la apariencia»), como los demás de
  administración, y **auditoría** `appearance.update`, con los campos cambiados (las imágenes,
  solo por su huella).

### Interfaz

- **Carga**: `useAppearance()` lee `GET /api/v1/appearance` antes de pintar la aplicación y guarda
  la última respuesta en `localStorage`. Así no hay parpadeo al recargar, y si el servidor no
  responde se usan los valores por defecto.
- **Mantine**:
  - De `marca` se generan los 10 tonos que necesita Mantine, con `marca` exacto en el tono
    principal (`primaryShade`), y `autoContrast` elige texto blanco o negro en los botones. En
    oscuro hace falta: el blanco sobre #4DABF7 da 2,48:1.
  - El resto de tokens se aplican con un `cssVariablesResolver`: `--mantine-color-dimmed`,
    `--mantine-color-default-border`, `--mantine-color-anchor`, `--mantine-color-body`,
    `--mantine-color-text`, colores de error, y variables propias `--cm-*` (foco, cabecera, marca
    suave).
  - Radios, fuentes y tamaños de títulos con `createTheme`.
- **Gráficos**: la paleta categórica no se configura. Está validada para daltonismo y cambiarla
  exige volver a validarla. Sus textos, rejilla y ejes (`chrome`) pasan a usar los tokens
  `texto`, `texto-secundario` y `fondo`.
- **Página** *Administración → Apariencia*:
  - un formulario por grupos, con selectores de color que muestran el contraste al lado (✓ o
    aviso);
  - subida de imágenes con vista previa sobre fondo claro y sobre la cabecera de color;
  - una vista previa en vivo (cabecera, menú, botones, campo con error, aviso, tabla y gráfico);
  - *Restaurar valores por defecto*, *Exportar* e *Importar*.
- **Cabecera y menú**:
  - logo, nombre y subtítulo en la cabecera;
  - variante de color con logo en negativo y texto blanco;
  - menú activo con fondo `marca-suave` y barra lateral de 4 px en `marca`.

## Revisión de estilos frente al manual

Cambios globales: valen para cualquier configuración y cierran los incumplimientos del apartado
anterior.

| Regla (manual) | Cambio |
| --- | --- |
| Contraste AA (3.1, 1.4.3, 1.4.11) | Tokens por defecto de la tabla anterior; validación al guardar |
| Un único `<h1>` (4.1) | El nombre de la cabecera deja de ser encabezado; el título de cada página pasa a `<h1>` (hoy `<h2>` en unas 20 páginas) y los niveles inferiores se reajustan |
| Saltar al contenido (4.1) | Enlace oculto hasta recibir el foco, primer elemento de la página |
| `<title>` por página (4.1) | `useDocumentTitle('Consultas')` → «Consultas – Cuadro de mando – Organización» |
| Pie (4.1) | Versión (de `/api/v1/info`), unidad responsable, declaración de accesibilidad y soporte, si están configurados |
| Foco visible (2.4.7) | `:focus-visible` con contorno de 2 px en `foco` y 2 px de separación, también en `forced-colors` |
| Botones (4.3) | Altura mínima de 40 px por defecto; botón de peligro con `error` |
| Radio (3.4) | 4 px en controles y 8 px en tarjetas y diálogos (configurable) |
| Tipografía (3.3) | Tamaños de títulos del manual (28/22/18 px), cuerpo de 16 px e interlineado de 1,5 |
| Obligatorios (4.4) | «(obligatorio)» en la etiqueta en lugar del asterisco, con un componente de etiqueta común |
| Notificaciones (4.6) | `autoClose` de 6 s como mínimo, con `role="status"` o `role="alert"` según el tipo |
| Movimiento (8.2) | `respectReducedMotion: true` |
| Aviso de acceso (6.1) | Texto configurable en la pantalla de acceso |
| Verificación (5.4, 8.6) | `@axe-core/playwright` en las pruebas E2E de las pantallas principales, que fallan con incidencias *serious* o *critical* |

Quedan **fuera** de #96 porque no son de estilo. Si se quieren, irían en issues aparte:

- formatos `es-ES` de números y fechas en las tablas de vista previa (7.3);
- paginación de 25 filas con selector (4.5);
- resumen de errores al inicio de los formularios (4.4);
- aviso de cierre de sesión por inactividad (4.8);
- PDF/UA y exportación ODS (5.3, 6.1; relacionado con #100);
- acceso con identidad corporativa y segundo factor (6.1, 8.4; relacionado con #41).

## Valores para el Ayuntamiento de Valladolid

Se cargan desde *Administración → Apariencia*, importando el JSON de abajo (*Importar* admite la
configuración sola, sin imágenes) y subiendo después los logotipos y el icono. Todos los valores
salen del manual; los contrastes se han comprobado con la misma fórmula.

| Campo | Valor |
| --- | --- |
| Nombre de la aplicación | El que se decida, p. ej. «Cuadro de mando» |
| Organización | Ayuntamiento de Valladolid (para el `<title>`, 4.1) |
| Logo para fondo oscuro | Escudo con letras **en negativo**, SVG oficial descargado de la [página de identidad corporativa](https://www.valladolid.es/es/temas/hacemos/identidad-corporativa?isprediction=1), versión en una línea (2.1). Al menos 40 px de alto (2.2) |
| Logo para fondo claro | Escudo color con letras, SVG oficial |
| Favicon | El escudo (símbolo), SVG oficial |
| Cabecera | De color (fondo `marca`), 56–64 px (4.1) |
| Tipografía | `"Trebuchet MS", "Segoe UI", Arial, sans-serif`; monoespaciada `Consolas, "Courier New", monospace` (3.3). No se descargan fuentes web |
| Radios | Controles 4 px, tarjetas y diálogos 8 px (3.4) |
| Modo oscuro | Según el sistema, con los tokens oscuros del manual (3.1), o *Solo claro* |
| Pie | Unidad responsable, enlace a la declaración de accesibilidad y canal de soporte (4.1, 5.1) |
| Aviso de acceso | «Sistema de uso exclusivo para fines municipales. La actividad queda registrada.» (6.1) |

| Token | Claro | Oscuro |
| --- | --- | --- |
| `marca` | #980046 | #F08DB8 |
| `marca-oscuro` | #4E1036 | #F5B3CF |
| `enlace` | #7A0038 | #F08DB8 |
| `marca-suave` | #FBEFF4 | #3A1F2B |
| `texto` | #1F1A1C | #EDE6E9 |
| `texto-secundario` | #5C5458 | #BFB5BA |
| `borde-control` | #8A8286 | #8A8286 |
| `fondo` | #FFFFFF | #1A1416 |
| `fondo-alt` | #F6F3F4 | #241C1F |
| `foco` | #005FCC | #7FB2FF |
| `error` | #B3261E | #FF8A80 |
| `exito` | #1E6B3A | #7DD99A |
| `aviso` | #8A5A00 | #F5C451 |
| `info` | #0B5C8A | #7CC4F0 |

En claro todos los valores son los de la tabla 3.1 del manual. En oscuro, el manual solo fija el
fondo, el texto y la marca. El resto se ha elegido en el mismo tono, cumpliendo AA sobre #1A1416.
Hay que comprobarlo con la validación de la pantalla antes de usarlo y, si se publica una versión
oscura oficial, sustituirlo. Con la marca oscura #F08DB8 el texto de los botones es oscuro
(7,97:1); el blanco no cumple.

Reglas del manual que dependen de quien configura, no del código:

- No usar los colores del escudo (#9D0015, #CB0015, #FFCC00…) como colores de interfaz (3.2).
- No redibujar ni recolorear el escudo: subir el SVG oficial tal cual (2.3).
- No usar los logotipos «en tu corazón» ni «VA!» (2.3).

```json
{
  "app_name": "Cuadro de mando",
  "organization": "Ayuntamiento de Valladolid",
  "header": "brand",
  "color_scheme": "auto",
  "font_family": "\"Trebuchet MS\", \"Segoe UI\", Arial, sans-serif",
  "font_family_mono": "Consolas, \"Courier New\", monospace",
  "radius": { "controls": 4, "cards": 8 },
  "colors": {
    "light": {
      "marca": "#980046", "marca-oscuro": "#4E1036", "enlace": "#7A0038",
      "marca-suave": "#FBEFF4", "texto": "#1F1A1C", "texto-secundario": "#5C5458",
      "borde-control": "#8A8286", "fondo": "#FFFFFF", "fondo-alt": "#F6F3F4",
      "foco": "#005FCC", "error": "#B3261E", "exito": "#1E6B3A", "aviso": "#8A5A00",
      "info": "#0B5C8A"
    },
    "dark": {
      "marca": "#F08DB8", "marca-oscuro": "#F5B3CF", "enlace": "#F08DB8",
      "marca-suave": "#3A1F2B", "texto": "#EDE6E9", "texto-secundario": "#BFB5BA",
      "borde-control": "#8A8286", "fondo": "#1A1416", "fondo-alt": "#241C1F",
      "foco": "#7FB2FF", "error": "#FF8A80", "exito": "#7DD99A", "aviso": "#F5C451",
      "info": "#7CC4F0"
    }
  },
  "login_notice": "Sistema de uso exclusivo para fines municipales. La actividad queda registrada."
}
```

## Fases

Tres PR, cada una con sus pruebas y su documentación:

1. **Revisión de estilos** (solo interfaz, sin configuración):
   - los tokens por defecto que cumplen AA;
   - el cambio de `<h1>`, saltar al contenido, `<title>` por página, foco, botones, radios,
     obligatorios, notificaciones y movimiento reducido;
   - axe-core en las pruebas E2E;
   - capturas regeneradas.

   Es la que más pantallas toca, pero cada cambio es pequeño.
2. **Apariencia en el servidor**:
   - modelo y validación (contrastes incluidos);
   - API pública y de administración, imágenes con sus cabeceras de seguridad;
   - exportar e importar;
   - permiso y auditoría;
   - pruebas de integración en PostgreSQL y Oracle.
3. **Pantalla de apariencia**:
   - página de administración con vista previa;
   - el tema aplicado desde la configuración;
   - cabecera de color, logo, favicon, pie y aviso de acceso;
   - E2E que cambia colores y logo y comprueba el resultado y axe;
   - manual de administración con la sección de apariencia y los valores del Ayuntamiento.

   Cierra #96.

## Decisiones

Aprobadas el 24/12/2026:

1. **Permiso**: uno nuevo, `appearance.manage` («Configurar la apariencia»).
2. **Valores del Ayuntamiento**: como JSON importable en la documentación, sin preajuste en la
   aplicación.
3. **Azul por defecto**: pasa a blue-8 de Mantine (#1971C2) para cumplir AA.
4. **Fuentes**: solo pilas de fuentes instaladas; no se suben fuentes web.
