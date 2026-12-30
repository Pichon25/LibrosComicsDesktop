# Fuentes investigadas

Comprobadas el 2026-12-30. Este archivo se genera con `python tools/fuentes_doc.py`; no lo edites a mano.

- **Integrada**: el buscador la consulta.
- **Sólo enlace externo**: no admite programas; se abre en el navegador.
- **Pendiente**: podría integrarse más adelante.
- **Descartada**: no funciona o su contenido no está autorizado.

## Integrada (25)

| Nombre | Tipo | Contenido | Idiomas | Integración | Condiciones | Estado | Descarga autorizada | Notas |
|---|---|---|---|---|---|---|---|---|
| [Apple Books](https://www.apple.com/es/apple-books/) | Tienda | Libros y cómics a la venta | Varios | iTunes Search API | API pública de Apple, ~20 consultas/min | Funciona | No: se compra en la tienda | Títulos, portadas, sinopsis y precios. |
| [Google Books y Google Play Books](https://play.google.com/store/books) | Tienda | Libros, muestras y ediciones | Varios | Google Books API v1 | API oficial. Sin clave propia responde 429 | Necesita tu clave gratuita | No: se lee o compra en Google | Conector hecho y probado con respuestas simuladas; con el servicio real sólo se ha visto el límite sin clave. |
| [Project Gutenberg](https://www.gutenberg.org) | Biblioteca digital | Clásicos de dominio público | Más de 60 | Catálogo OPDS | Uso por programa mediante OPDS | Funciona | Sí: dominio público |  |
| [textos.info](https://www.textos.info) | Biblioteca digital | Clásicos en español | Español | Catálogo OPDS | Catálogo abierto | Funciona | Sí: dominio público o licencia libre |  |
| [Open Library](https://openlibrary.org) | Biblioteca digital | Fichas de millones de libros | Varios | API oficial | API abierta | Funciona | Sólo dominio público; los préstamos se abren en su web |  |
| [Internet Archive · Libros](https://archive.org/details/texts) | Biblioteca digital | Libros digitalizados | Varios | API oficial | API abierta | Funciona | Sólo escaneos anteriores a 1931 de bibliotecas o marcados como dominio público | Las licencias que declaran los usuarios no son fiables: esas obras quedan pendientes de verificar. |
| [Internet Archive · Cómics](https://archive.org/details/comics) | Biblioteca digital | Cómics antiguos | Varios | API oficial | API abierta | Funciona | Sólo dominio público comprobable |  |
| [Standard Ebooks](https://standardebooks.org) | Biblioteca digital | Clásicos muy cuidados | Inglés | Canal Atom de novedades | El catálogo OPDS completo es para mecenas (401) | Funciona, con límites | En su web |  |
| [Wikisource](https://es.wikisource.org) | Biblioteca digital | Textos libres | Español y otros | API de MediaWiki y WS Export | Pide identificar a quien la usa con un contacto | Necesita configuración | Sí: licencia libre |  |
| [Biblioteca Virtual Miguel de Cervantes](https://www.cervantesvirtual.com) | Biblioteca digital | Literatura hispánica | Español, catalán, gallego | Punto SPARQL de datos abiertos | Datos abiertos; la web bloquea programas | Funciona | No: se lee en su web |  |
| [Europeana](https://www.europeana.eu/es) | Biblioteca digital | Fondos de bibliotecas europeas | Varios | API oficial | Pide una clave gratuita | Necesita tu clave gratuita | No: se lee en cada biblioteca | Comprobada con la clave pública de demostración, que no sirve para uso normal. |
| [HathiTrust](https://www.hathitrust.org) | Biblioteca digital | Bibliotecas universitarias | Varios | Bibliographic API, sólo por identificador | Su buscador bloquea programas | Funciona, sólo por ISBN | No: se lee en su web |  |
| [Ebooks libres et gratuits](https://www.ebooksgratuits.com) | Biblioteca digital | Clásicos en francés | Francés | Catálogo OPDS | Catálogo abierto | Funciona | Sí: dominio público |  |
| [Aozora Bunko](https://www.aozora.gr.jp) | Biblioteca digital | Clásicos japoneses | Japonés | Índice público | Dominio público en Japón | Funciona | Sí |  |
| [Unglue.it](https://unglue.it) | Repositorio público | Libros con licencia abierta | Inglés y otros | Catálogo OPDS | Catálogo abierto | Funciona | Sí: licencia Creative Commons |  |
| [Open Textbook Library](https://open.umn.edu/opentextbooks) | Repositorio público | Manuales universitarios | Inglés | Listado JSON | Público; pide pocas consultas | Funciona | Sí, si enlaza el archivo |  |
| [OpenStax](https://openstax.org) | Repositorio público | Libros de texto | Inglés, español | API pública de su catálogo | Creative Commons | Funciona | Sí: PDF |  |
| [Registro de catálogos OPDS (Thorium)](https://thorium.edrlab.org) | Repositorio público | Directorio de bibliotecas con OPDS | Varios | API del registro | Público | Funciona | Según cada catálogo | Se usa para descubrir catálogos nuevos, no como fuente de libros. |
| [Grand Comics Database](https://www.comics.org) | Cómic y manga | Fichas de series y números | Varios | API pública | Datos CC BY-SA | Funciona | No |  |
| [AniList](https://anilist.co) | Cómic y manga | Fichas de manga y novela ligera | Japonés, inglés | API GraphQL | Uso no comercial | Funciona | No |  |
| [Pepper&Carrot](https://www.peppercarrot.com) | Cómic y manga | Webcómic libre | Más de 40 | Datos publicados por su autor | CC BY | Funciona | Sí |  |
| [Lemmy](https://lemmy.world/c/books) | Foro o comunidad | Comunidades de libros y cómics | Inglés, algo de español | API pública | Público, sin cuenta | Funciona | Nunca directa: enlaces por verificar | Sirve también para descubrir comunidades. |
| [Foro ¡¡Ábrete libro!!](https://www.abretelibro.com/foro/) | Foro o comunidad | Foro literario | Español | Canal Atom | robots.txt prohíbe su buscador | Funciona, sólo lo reciente | No |  |
| [MobileRead](https://www.mobileread.com/forums/) | Foro o comunidad | Foro de libros electrónicos | Inglés | Canal RSS | robots.txt prohíbe su buscador | Funciona, sólo lo reciente | En el foro |  |
| [Canales públicos de Telegram](https://telegram.org/faq_channels/es) | Telegram | Publicaciones de canales | Varios | Vista previa web t.me/s/… | Sólo canales públicos, sin cuenta | Funciona | Nunca | Telegram no tiene buscador público. Se miraron unos 45 nombres de editoriales y bibliotecas: ninguno era un canal oficial de libros activo, así que no se incluye ninguno. |

## Sólo enlace externo (34)

| Nombre | Tipo | Contenido | Idiomas | Integración | Condiciones | Estado | Descarga autorizada | Notas |
|---|---|---|---|---|---|---|---|---|
| [Amazon](https://www.amazon.es) | Tienda | Libros y cómics | Varios | Product Advertising API, sólo para afiliados con ventas | Prohíbe la extracción automática | Sin acceso para programas | No | No hay API abierta y sus condiciones prohíben leer la web con programas. |
| [Casa del Libro](https://www.casadellibro.com) | Tienda | Libros en español | Español | Ninguno para programas | robots.txt lo prohíbe | Web operativa | No | Sin API pública. Se abre la portada: no se encontró una dirección de búsqueda fiable. |
| [Fnac](https://www.fnac.es) | Tienda | Libros y cómics | Español | Ninguno para programas | robots.txt lo prohíbe; responde 403 | Bloquea programas | No | Sin API pública. Se abre la portada. |
| [Kobo](https://www.kobo.com/es/es) | Tienda | Libros y cómics digitales | Varios | Ninguno para programas | Responde 403 a los programas | Bloquea programas | No | Sin API pública. |
| [Barnes & Noble](https://www.barnesandnoble.com) | Tienda | Libros en inglés | Inglés | Ninguno para programas | Responde 404 a los programas | Bloquea programas | No | Sin API pública. Se abre la portada. |
| [Todos tus libros](https://www.todostuslibros.com) | Tienda | Librerías independientes de España | Español | Ninguno para programas | robots.txt lo prohíbe | Web operativa | No | La consulta de existencias por programa es para librerías asociadas. |
| [Agapea](https://www.agapea.com) | Tienda | Libros en español | Español | Ninguno para programas | Sin API ni canal | Web operativa | No | Sólo ofrece páginas web. |
| [Smashwords](https://www.smashwords.com) | Tienda | Autoedición | Inglés | Su canal Atom ya no existe (404) | — | Canal retirado | No | Se quedó sin canal público. |
| [Biblioteca Digital Hispánica](https://bdh.bne.es) | Biblioteca digital | Fondos de la BNE | Español | Ninguno para programas | Responde 403 | Bloquea programas | En su web | Parte de sus fondos aparece en Europeana. |
| [Hispana](https://hispana.mcu.es) | Biblioteca digital | Colecciones digitales de España | Español y otras | OAI-PMH (recolección, sin búsqueda) | Datos abiertos | Web operativa | En cada biblioteca | Su protocolo no permite buscar. Sus fondos llegan por Europeana. |
| [Galiciana](https://biblioteca.galiciana.gal) | Biblioteca digital | Patrimonio de Galicia | Gallego, español | Ninguno para programas | — | Web operativa | En su web |  |
| [eBiblio](https://www.ebiblio.es) | Biblioteca digital | Préstamo digital público en España | Español | Ninguno para programas | Préstamo con carné | Certificado de seguridad no válido al comprobarla | No: préstamo con DRM | Es un servicio de préstamo: hay que usar su aplicación y tu carné. |
| [Gallica](https://gallica.bnf.fr) | Biblioteca digital | Fondos de la BnF | Francés | SRU documentado, pero responde 403 | — | Bloquea programas | En su web |  |
| [Library of Congress](https://www.loc.gov/books/) | Biblioteca digital | Fondos digitalizados | Inglés | API JSON documentada, pero responde 403 | — | Bloquea programas | En su web |  |
| [Faded Page](https://www.fadedpage.com) | Biblioteca digital | Dominio público de Canadá | Inglés | Sólo web | Los plazos de Canadá difieren de los de la UE | Web operativa | En su web | Obras que en Europa pueden seguir protegidas. |
| [Project Gutenberg Australia](https://gutenberg.net.au) | Biblioteca digital | Dominio público de Australia | Inglés | Sólo web | Los plazos difieren de los de la UE | Web operativa | En su web |  |
| [The Online Books Page](https://onlinebooks.library.upenn.edu) | Biblioteca digital | Índice de libros gratuitos | Inglés | Web y canal RSS de novedades | robots.txt pide espera | Web operativa | En cada sitio |  |
| [Liber Liber](https://liberliber.it) | Biblioteca digital | Clásicos en italiano | Italiano | Sólo web | — | Web operativa | En su web |  |
| [Project Runeberg](https://runeberg.org) | Biblioteca digital | Clásicos nórdicos | Sueco y otros | Sólo web | — | Web operativa | En su web |  |
| [Ciudad Seva](https://ciudadseva.com) | Biblioteca digital | Cuentos en español | Español | Sólo web | Mezcla dominio público y obras protegidas | Web operativa | No |  |
| [Feedbooks](https://www.feedbooks.com) | Biblioteca digital | Dominio público y venta | Varios | OPDS | robots.txt prohíbe todo acceso | No permitido | En su web |  |
| [Elejandría](https://www.elejandria.com) | Biblioteca digital | Clásicos en español | Español | Sólo web | robots.txt lo prohíbe | Web operativa | En su web |  |
| [ManyBooks](https://manybooks.net) | Biblioteca digital | Clásicos y autoedición | Inglés | Sólo web | Responde 403 | Bloquea programas | En su web |  |
| [SciELO Livros](https://books.scielo.org) | Repositorio público | Libros académicos | Portugués, español | Sólo web | robots.txt sólo admite grandes buscadores | No permitido | En su web |  |
| [Goodreads](https://www.goodreads.com) | Catálogo bibliográfico | Reseñas y ediciones | Varios | API cerrada | robots.txt lo prohíbe | Web operativa | No |  |
| [LibraryThing](https://www.librarything.com) | Catálogo bibliográfico | Reseñas y ediciones | Varios | Ninguno para programas | Responde 403 | Bloquea programas | No |  |
| [Tebeosfera](https://www.tebeosfera.com) | Cómic y manga | Catálogo del tebeo español | Español | Ninguno para programas | No entrega contenido a los programas | Web operativa | No | La mejor referencia del cómic español, pero sólo se consulta en su web. |
| [Digital Comic Museum](https://digitalcomicmuseum.com) | Cómic y manga | Cómics de dominio público | Inglés | Ninguno para programas | Responde 403; descarga con cuenta | Bloquea programas | En su web, con cuenta |  |
| [Comic Book Plus](https://comicbookplus.com) | Cómic y manga | Cómics de dominio público | Inglés | Ninguno para programas | Responde 403 | Bloquea programas | En su web |  |
| [GlobalComix](https://globalcomix.com) | Cómic y manga | Cómic digital oficial | Inglés | Sólo web | Lectura gratuita y de pago | Web operativa | No |  |
| [itch.io](https://itch.io/comics) | Cómic y manga | Cómic independiente | Varios | Sólo web | Lo decide cada autor | Web operativa | En su web |  |
| [WEBTOON, Tapas, J-Novel Club](https://www.webtoons.com/es/) | Cómic y manga | Lectura oficial en línea | Varios | Ninguno para programas | robots.txt lo prohíbe | Webs operativas | No |  |
| [Reddit](https://www.reddit.com/r/libros/) | Foro o comunidad | Foros de lectura | Varios | API con cuenta y aprobación | robots.txt prohíbe todo acceso | No permitido | No |  |
| [Mediavida y Vandal](https://www.mediavida.com/foro/libros-comics) | Foro o comunidad | Foros generales | Español | Ninguno para programas | Verificación contra robots; sin canal | Bloquean programas | No |  |

## Pendiente (7)

| Nombre | Tipo | Contenido | Idiomas | Integración | Condiciones | Estado | Descarga autorizada | Notas |
|---|---|---|---|---|---|---|---|---|
| [Lektu](https://lektu.com) | Tienda | Libros y cómics sin DRM | Español | Ninguno para programas | — | La página de búsqueda ya no responde como tienda | No | Hay que ver si el servicio continúa. |
| [Biblioteca Digital del Patrimonio Iberoamericano](http://www.iberoamericadigital.net) | Biblioteca digital | Bibliotecas nacionales iberoamericanas | Español, portugués | Ninguno para programas | — | No responde | En su web | Su dominio no se pudo localizar en la última comprobación. |
| [DOAB y OAPEN](https://directory.doabooks.org) | Repositorio público | Libros académicos abiertos | Varios | API REST, que rechaza esta conexión (403) | Datos abiertos | No accesible | Sí, en su web | Muchos de sus libros llegan por Unglue.it. |
| [The Anarchist Library](https://theanarchistlibrary.org) | Repositorio público | Ensayo político | Inglés | Catálogo OPDS | Licencias diversas | Funciona | Según cada texto | Se puede añadir como fuente OPDS propia: no declara la licencia de cada obra. |
| [Inventaire](https://inventaire.io) | Catálogo bibliográfico | Fichas de Wikidata | Varios | API abierta | Datos abiertos | Funciona | No | Repite lo que ya da Open Library. |
| [Comic Vine, ISBNdb, DPLA, Hardcover](https://comicvine.gamespot.com) | Catálogo bibliográfico | Fichas | Inglés | API con clave | Alta obligatoria; ISBNdb es de pago | Sin comprobar | No | Hace falta una cuenta para probarlas. |
| [Mastodon](https://mastodon.social/tags/libros) | Foro o comunidad | Etiquetas como #libros | Varios | API pública por etiqueta | Pública | Funciona | No | Sin cuenta sólo se puede leer una etiqueta, no buscar un título. |

## Descartada (3)

| Nombre | Tipo | Contenido | Idiomas | Integración | Condiciones | Estado | Descarga autorizada | Notas |
|---|---|---|---|---|---|---|---|---|
| [Freeditorial](https://freeditorial.com) | Biblioteca digital | Clásicos | Español | — | — | No responde (dominio sin localizar) | — | El sitio no existe en la última comprobación. |
| [Zenodo](https://zenodo.org) | Repositorio público | Publicaciones científicas | Varios | API | robots.txt no admite su uso general | No integrada | En su web | Apenas contiene libros. |
| [MangaDex](https://mangadex.org) | Cómic y manga | Traducciones de aficionados | Varios | API | Aloja obras sin autorización de sus editoriales | Funciona | No | Su contenido no está autorizado. |
