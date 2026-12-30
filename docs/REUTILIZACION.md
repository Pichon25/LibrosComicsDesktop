# Relación con Manga Desktop y licencias

Libros & Cómics Desktop es una aplicación independiente. Parte de código de
[Manga Desktop](https://github.com/Pichon25/MangaDesktop), del mismo autor, que se copió y adaptó sin modificar el
proyecto original. No comparten base de datos, configuración, carpeta de datos, ejecutable ni historial de Git, y se
pueden usar a la vez.

## Qué se reutiliza

| Grado | Módulos |
|---|---|
| Igual o casi igual | `core/{jobs,tasks,logging_setup}`, `exporters/{epub,kobo,pdf}`, `optimizer/*`, `readers/epub`, `sources/http`, `utils/{files,text,xhtml}`; en la interfaz `image_view`, `remote_covers`, `bg`, `widgets`, `icons`, `covers`, `profile_editor`, `styles/manager` |
| Adaptado | conectores de Gutenberg, Open Library, Standard Ebooks, Wikisource e Internet Archive; `sources/registry`, `sources/base`, `core/paths`, `styles/theme` (paleta y tipografía propias), editor de portadas, carga de páginas |
| Nuevo | base de datos y repositorios, biblioteca con series, sagas, arcos y colecciones, importador, duplicados, `formats/*` (CBR, RAR, 7Z, ComicInfo.xml, edición de EPUB), fuentes declarativas y OPDS, conectores de textos.info, Ebooks libres et gratuits, Pepper&Carrot y Aozora Bunko, plan y vista previa de exportación, visor de cómics, lectores de libros y PDF, las diez secciones |

## Licencias de las dependencias

| Componente | Licencia |
|---|---|
| Qt / PySide6 | LGPL-3.0 (también GPL y comercial) |
| Pillow | MIT-CMU |
| OpenCV (opencv-python-headless) | Apache-2.0 |
| NumPy | BSD-3-Clause |
| httpx | BSD-3-Clause |
| PyYAML | MIT |
| PyInstaller (sólo para compilar) | GPL-2.0-or-later con excepción para los programas empaquetados |

RAR y 7Z se abren con herramientas que ya están en el equipo (`tar` de Windows, 7-Zip o UnRAR). No se distribuyen
con la aplicación.
