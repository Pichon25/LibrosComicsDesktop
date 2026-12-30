<p align="center"><img src="assets/libros_comics.png" width="112" alt="Icono de Libros & Cómics Desktop"></p>
<h1 align="center">Libros & Cómics Desktop</h1>
<p align="center">Tu biblioteca de libros, cómics, novelas gráficas e integrales en Windows: organiza, lee, descubre obras
de dominio público y prepara tus archivos para el lector Kobo.</p>

![Inicio](docs/capturas/inicio.png)

## Índice

[Qué es](#qué-es) · [Capturas](#capturas) · [Requisitos](#requisitos) · [Instalación](#instalación-en-windows) ·
[Primeros pasos](#primeros-pasos) · [Tus datos](#dónde-se-guardan-tus-datos) · [Formatos](#formatos-compatibles) ·
[Lectores](#lectores) · [Fuentes](#fuentes) · [Plugins](#plugins) · [Kobo](#optimización-para-kobo) ·
[Exportaciones](#exportaciones) · [Compilar el EXE](#compilar-el-exe) · [Limitaciones](#limitaciones) ·
[Pruebas](#pruebas) · [Licencia](#licencia)

## Qué es

Una aplicación de escritorio en español que funciona sin cuenta y, salvo para buscar en las fuentes, sin conexión.

- **Biblioteca** de libros, series, tomos, números sueltos, integrales, sagas, arcos y colecciones propias.
- **Importación** de archivos y carpetas. Los originales no se mueven, cambian ni borran.
- **Metadatos**: lee y escribe `ComicInfo.xml`, lee y edita los de EPUB, y permite elegir, recortar o cambiar portadas.
- **Duplicados**: señala copias exactas, posibles ediciones y la misma obra en dos formatos. Nunca borra nada sola.
- **Lectores** de cómic, EPUB y PDF que recuerdan la página, los marcadores y los ajustes.
- **Buscador global** en 24 fuentes de internet y en tu biblioteca. Indica si cada obra se descarga, se compra, se presta o está sin verificar.
- **Optimizador para Kobo** con comparación antes y después.
- **Exportación** por lotes con vista previa de las carpetas antes de empezar.

Es independiente de [Manga Desktop](https://github.com/Pichon25/MangaDesktop), del mismo autor: reutiliza parte de su
código, pero no comparte datos y las dos se pueden usar a la vez. Detalles en
[docs/REUTILIZACION.md](docs/REUTILIZACION.md).

## Capturas

Hechas con una biblioteca inventada.

![Buscador global](docs/capturas/explorar.png)

| Mi biblioteca | Colecciones |
|---|---|
| ![Mi biblioteca](docs/capturas/biblioteca.png) | ![Colecciones](docs/capturas/colecciones.png) |

| Visor de cómics | Lector de libros |
|---|---|
| ![Visor de cómics](docs/capturas/lector_comic.png) | ![Lector de libros](docs/capturas/lector_libro.png) |

| Optimizador | Exportaciones |
|---|---|
| ![Optimizador](docs/capturas/optimizador.png) | ![Exportaciones](docs/capturas/exportaciones.png) |

## Requisitos

- Windows 10 u 11 de 64 bits. Se ha desarrollado y probado en **Windows 11**; en Windows 10 no se ha probado.
- **Python 3.10 o superior**. La versión probada es la **3.14**.
- Alrededor de 1 GB libre para las dependencias, además de tu biblioteca.

## Instalación en Windows

No hace falta saber programar.

1. **Instala Python** desde <https://www.python.org/downloads/>. En la primera pantalla marca
   **«Add python.exe to PATH»** y pulsa *Install Now*.
2. **Descarga el proyecto**: en esta página, botón verde *Code → Download ZIP*.
3. **Descomprímelo en una ruta corta**: `C:\LibrosComicsDesktop`. Con rutas muy largas, Windows puede no cargar
   algunas piezas y la aplicación no se abre.
4. **Haz doble clic en `iniciar.bat`**. La primera vez descarga lo necesario y tarda unos minutos. Después abre
   directamente la aplicación.

Para actualizar, descarga el ZIP nuevo y sustituye los archivos. Tu biblioteca está en otra carpeta y no se toca.

<details><summary>Los mismos pasos a mano, en PowerShell</summary>

```powershell
git clone https://github.com/Pichon25/LibrosComicsDesktop.git C:\LibrosComicsDesktop
cd C:\LibrosComicsDesktop
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```
</details>

**Si no se abre**, ejecuta el autodiagnóstico. Usa una carpeta temporal, no tu biblioteca, y debe terminar en
`SELFTEST CORRECTO`:

```powershell
.\.venv\Scripts\python.exe main.py --selftest selftest.txt
```

## Primeros pasos

1. **Importa**: arrastra archivos o carpetas a la ventana, o pulsa `Ctrl+I`. Verás lo detectado (serie, número,
   autor) y podrás corregirlo antes de añadirlo. Puedes copiar los archivos o dejarlos donde están.
2. **Organiza**: selecciona varias obras para agruparlas en series, sagas o colecciones. Agrupar sólo cambia la ficha.
3. **Lee**: doble clic en una portada. *Inicio* te ofrece seguir donde lo dejaste.
4. **Descubre**: busca en *Buscador global* y filtra por idioma, tipo de fuente y disponibilidad. Las descargas entran solas en la biblioteca.
5. **Exporta**: elige obras y formato, revisa la vista previa y pulsa exportar.

## Dónde se guardan tus datos

En `%LOCALAPPDATA%\LibrosComicsDesktop`, fuera de la carpeta del programa: `data` (base de datos y configuración),
`biblioteca`, `portadas`, `plugins`, `cache`, `logs` y `exportaciones`. En *Configuración* puedes guardar una copia de
la base de datos y cambiar la carpeta de la biblioteca.

**Modo portátil**: crea un archivo vacío `portable.txt` junto al programa y los datos irán a `datos_usuario`, a su lado.

## Formatos compatibles

| Formato | Importar | Leer | Exportar |
|---|:-:|:-:|:-:|
| CBZ, ZIP | ✓ | ✓ | CBZ |
| CBR, RAR, CB7, 7Z | ✓ (ver nota) | ✓ | a CBZ o PDF |
| Carpeta de imágenes | ✓ | ✓ | a CBZ o PDF |
| PDF | ✓ | ✓ | los cómics, a CBZ o PDF; los libros se copian |
| EPUB, KEPUB | ✓ | ✓ | EPUB, KEPUB, PDF |
| TXT | ✓ | ✓ | EPUB, KEPUB, PDF |

**CBR, RAR y 7Z** se abren con el `tar` que trae Windows. Si falla con un archivo, instala
[7-Zip](https://www.7-zip.org/): la aplicación lo detecta. *Configuración* muestra qué herramienta se usa.

Los archivos con **DRM** no se pueden abrir y la aplicación no intenta quitarlo.

## Lectores

**Cómics**: página simple, doble, doble inteligente (respeta portadas y láminas apaisadas) y tira continua; lectura de
izquierda a derecha o al revés; ajuste, zoom, giro, miniaturas y marcadores.

**Libros**: letra, tamaño, interlineado, márgenes y color de página; índice, búsqueda y marcadores.

**PDF**: página o desplazamiento continuo, índice, búsqueda y zoom.

| Tecla | Acción |
|---|---|
| `←` `→` `Espacio` | Pasar página |
| `F` o `F11` | Pantalla completa (`F`, sólo en cómics) |
| `B` | Añadir marcador |
| `G` | Ir a una página (cómics y PDF) |
| `1` `2` `3` `4` | Simple, doble, inteligente, tira (cómics) |
| `N` `P` | Siguiente y anterior de la serie (cómics) |
| `I` · `A` | Índice (libros y PDF) · ajustes de lectura (libros) |
| `Ctrl+1` … `Ctrl+0` | Cambiar de sección en la ventana principal |

## Fuentes

*Buscador global* consulta a la vez las fuentes activas. Se puede buscar por título, autor, ISBN, editorial, serie,
colección, tomo, número, año y género. Cada fuente recibe sólo los campos que entiende y la aplicación dice cuáles se
han saltado.

| Tipo | Fuentes | Descarga desde la aplicación |
|---|---|---|
| Bibliotecas | Project Gutenberg, textos.info, Wikisource (1), Ebooks libres et gratuits, Aozora Bunko, Internet Archive (libros y cómics), Open Library | Sólo dominio público o licencia libre |
| Bibliotecas, en su web | Standard Ebooks, Biblioteca Virtual Miguel de Cervantes, Europeana (2), HathiTrust (sólo por ISBN) | No |
| Repositorios | Unglue.it, Open Textbook Library, OpenStax, Pepper&Carrot | Sí, con licencia abierta |
| Tiendas | Apple Books, Google Books (2) | No: se compra en la tienda |
| Catálogos | Grand Comics Database, AniList | No: sólo fichas |
| Comunidades | Lemmy, Ábrete libro, MobileRead | No: se lee la publicación y se comprueban sus enlaces |
| Telegram | Los canales públicos que tú añadas | No: igual que las comunidades |

(1) Pide un correo o una web de contacto, que sólo se envía a Wikimedia. (2) Pide una clave gratuita tuya. Se escriben
en *Configuración → Fuentes de búsqueda* y las claves se guardan cifradas con Windows.

**Qué significa cada estado**

| Estado | Botón de descarga |
|---|:-:|
| Descarga gratuita autorizada · Dominio público · Licencia abierta | Sí |
| Acceso gratuito limitado (préstamo o vista previa) · Disponible en tienda · Enlace externo · Sólo ficha | No |
| Pendiente de verificar (foros, Telegram y obras sin licencia clara) · No disponible | No |

- **Otras webs**: Amazon, Casa del Libro, Fnac, Kobo y otras no ofrecen acceso a programas. *Buscar en otras webs* las
  abre en tu navegador. El estudio completo está en [docs/FUENTES_INVESTIGADAS.md](docs/FUENTES_INVESTIGADAS.md).
- **Fuentes descubiertas**: busca catálogos y comunidades nuevos. No se usan hasta que los validas.
- **Cómics en español**: hoy la única fuente incluida con cómics descargables en español de forma segura es Pepper&Carrot.
- El **dominio público** depende del país. Comprueba las normas del tuyo.

**Seguridad**: se respeta `robots.txt` en foros y Telegram, se avisa de enlaces rotos o que llevan a otro sitio, y cada
archivo descargado se examina antes de entrar en la biblioteca. Se rechazan los programas, los comprimidos que los
contienen y lo que supere el tamaño máximo. Nada de lo descargado se ejecuta. No es un antivirus.

## Plugins

Añade catálogos OPDS, canales RSS o Atom, índices propios en JSON o YAML y carpetas desde *Fuentes → Añadir fuente…*,
o deja su archivo en `%LOCALAPPDATA%\LibrosComicsDesktop\plugins`. Estos archivos sólo contienen datos y no ejecutan
nada.

También se admiten conectores en Python. Son programas con tus mismos permisos, así que no se ejecutan hasta que los
autorizas. El formato completo está en [docs/FUENTES.md](docs/FUENTES.md) y hay ejemplos en [`plugins/`](plugins).

## Optimización para Kobo

Referencia: **Kobo Clara BW** (1072×1448, 16 grises).

| Perfil | Qué hace |
|---|---|
| Original | No toca las imágenes |
| Equilibrado E-Ink | Ajusta la resolución y pasa a grises las páginas en blanco y negro, con prioridad a la legibilidad |
| Máxima compresión legible | Comprime más y limpia el fondo del papel, protegiendo trazos y texto |
| Personalizado | Todos los ajustes a mano |

Puedes comparar una página antes y después, estimar el tamaño final y procesar varias obras a la vez. También reduce
las imágenes de los EPUB. Siempre crea archivos nuevos.

## Exportaciones

- **Cómics** a CBZ o PDF: uno por obra, unidos en un integral o en tomos de N números.
- **Libros** a EPUB, KEPUB o PDF, con índice, portada y metadatos.
- **Carpetas** por saga, serie, colección o autor. La vista previa enseña el resultado antes de escribir nada:

```
Mi colección/
├── Saga A/
│   ├── Saga A - Volumen 01.cbz
│   └── Saga A - Volumen 02.cbz
└── Saga B/
    └── Saga B - Volumen 01.cbz
```

Para pasarlos a la Kobo, conéctala por USB y elige su unidad como destino.

## Compilar el EXE

Haz doble clic en `crear_exe.bat`. Crea `dist\LibrosComicsDesktop\LibrosComicsDesktop.exe`, que incluye Python, las
dependencias y las fuentes. Mueve siempre la carpeta completa. Con `crear_exe.bat onefile` crea además un único archivo.

El ejecutable **no está firmado**. En equipos con *Control inteligente de aplicaciones*, Windows lo bloquea; en ese caso
usa `iniciar.bat`.

La versión 1.0.0 se ha compilado y probado en Windows 11 con ese
control desactivado, también fuera de la carpeta del proyecto y sin Python en la ruta. De la 1.1.0 se ha compilado la
carpeta y ha pasado el autodiagnóstico. No se ha probado en un Windows
recién instalado.

## Limitaciones

- No se ha probado en una Kobo física. Los EPUB y KEPUB pasan EPUBCheck, pero su aspecto en el dispositivo está sin comprobar.
- Sólo se ha probado con archivos RAR del formato antiguo (RAR4). RAR5 está sin comprobar.
- Un libro en PDF no se convierte a EPUB: se copia tal cual.
- MOBI y AZW3 no son compatibles.
- El catálogo de cómics de Internet Archive es pequeño a propósito: sólo incluye obras anteriores a 1931 marcadas como
  dominio público, y está sobre todo en inglés.
- Google Books sólo se ha probado con respuestas simuladas, porque su servicio exige una clave. Europeana se ha probado
  con su clave pública de demostración.
- La aplicación no puede saber si lo que se comparte en un foro o canal está autorizado: lo deja sin descarga.
- Las fuentes dependen de webs ajenas y pueden cambiar o dejar de responder. *Fuentes → Comprobar* muestra su estado.
- La interfaz sólo está en español.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe tools\run_tests.py
```

Las pruebas usan archivos creados al vuelo y una carpeta de datos temporal. `tests/test_red.py` consulta las fuentes
reales; para omitirla define `LIBROSCOMICS_SKIP_NET=1`. Otras comprobaciones: `tools/ui_audit.py` (capturas, textos
cortados y contraste) y `tools/epubcheck.py` (valida los EPUB con
[EPUBCheck](https://www.w3.org/publishing/epubcheck/); necesita Java).

**Estado de la versión 1.1.0** (30 de diciembre de 2026, Windows 11, Python 3.14):

| Comprobación | Resultado |
|---|---|
| Pruebas sin red | 142 correctas |
| Pruebas con las fuentes reales | 23 correctas; Wikisource, omitida porque requiere configurar un contacto |
| Auditoría visual, 42 pantallas por tema | Sin incidencias |
| Autodiagnóstico del EXE | Correcto |
| EPUBCheck 5.4.0 | No se ha repetido: la exportación no ha cambiado desde la 1.0.0 (6 de 6 sin errores) |

## Licencia

**Este proyecto todavía no tiene licencia.** Mientras no se elija una, se aplican los derechos de autor por defecto: se
puede ver el código, pero no hay permiso general para copiarlo, modificarlo o redistribuirlo. Las licencias de las
dependencias están en [docs/REUTILIZACION.md](docs/REUTILIZACION.md).

Las obras de las fuentes conservan su propia licencia.
