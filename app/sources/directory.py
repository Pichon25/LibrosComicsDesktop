"""Tabla de las fuentes investigadas: qué ofrece cada una, cómo se puede usar y qué se decidió.

Cada fila sale de una comprobación real hecha en la fecha ``CHECKED``. ``search`` sólo se rellena si se comprobó que la
dirección lleva a resultados o si es la forma documentada por el sitio; sin ella se abre la portada.
``python tools/fuentes_doc.py`` genera ``docs/FUENTES_INVESTIGADAS.md`` a partir de esta tabla.
"""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass

CHECKED = "2026-12-30"
INTEGRATED, EXTERNAL, PENDING, DISCARDED = "integrada", "externa", "pendiente", "descartada"
DECISIONS = {INTEGRATED: ("Integrada", "ok"), EXTERNAL: ("Sólo enlace externo", "accent"), PENDING: ("Pendiente", "warn"),
             DISCARDED: ("Descartada", "err")}
STORE, LIBRARY, REPO, COMMUNITY, TELEGRAM, CATALOG, COMIC = ("Tienda", "Biblioteca digital", "Repositorio público", "Foro o comunidad", "Telegram",
                                                             "Catálogo bibliográfico", "Cómic y manga")


@dataclass(frozen=True)
class Entry:
    name: str
    url: str
    kind: str
    content: str
    languages: str
    method: str
    terms: str
    status: str
    download: str
    decision: str
    reason: str = ""
    source_id: str = ""
    search: str = ""
    books: bool = True
    comics: bool = False

    def link(self, query: str) -> str:
        return self.search.replace("{q}", urllib.parse.quote_plus(query)) if self.search and query.strip() else self.url


E = Entry
WEB = "Ninguno para programas"
ENTRIES: list[Entry] = [
    # ------------------------------------------------------------------ tiendas
    E("Apple Books", "https://www.apple.com/es/apple-books/", STORE, "Libros y cómics a la venta", "Varios", "iTunes Search API", "API pública de Apple, ~20 consultas/min",
      "Funciona", "No: se compra en la tienda", INTEGRATED, "Títulos, portadas, sinopsis y precios.", "applebooks", comics=True),
    E("Google Books y Google Play Books", "https://play.google.com/store/books", STORE, "Libros, muestras y ediciones", "Varios", "Google Books API v1",
      "API oficial. Sin clave propia responde 429", "Necesita tu clave gratuita", "No: se lee o compra en Google", INTEGRATED,
      "Conector hecho y probado con respuestas simuladas; con el servicio real sólo se ha visto el límite sin clave.", "googlebooks",
      "https://play.google.com/store/search?q={q}&c=books", comics=True),
    E("Amazon", "https://www.amazon.es", STORE, "Libros y cómics", "Varios", "Product Advertising API, sólo para afiliados con ventas",
      "Prohíbe la extracción automática", "Sin acceso para programas", "No", EXTERNAL, "No hay API abierta y sus condiciones prohíben leer la web con programas.",
      search="https://www.amazon.es/s?k={q}", comics=True),
    E("Casa del Libro", "https://www.casadellibro.com", STORE, "Libros en español", "Español", WEB, "robots.txt lo prohíbe", "Web operativa", "No", EXTERNAL,
      "Sin API pública. Se abre la portada: no se encontró una dirección de búsqueda fiable.", comics=True),
    E("Fnac", "https://www.fnac.es", STORE, "Libros y cómics", "Español", WEB, "robots.txt lo prohíbe; responde 403", "Bloquea programas", "No", EXTERNAL,
      "Sin API pública. Se abre la portada.", comics=True),
    E("Kobo", "https://www.kobo.com/es/es", STORE, "Libros y cómics digitales", "Varios", WEB, "Responde 403 a los programas", "Bloquea programas", "No", EXTERNAL,
      "Sin API pública.", search="https://www.kobo.com/es/es/search?query={q}", comics=True),
    E("Barnes & Noble", "https://www.barnesandnoble.com", STORE, "Libros en inglés", "Inglés", WEB, "Responde 404 a los programas", "Bloquea programas", "No", EXTERNAL,
      "Sin API pública. Se abre la portada.", comics=True),
    E("Todos tus libros", "https://www.todostuslibros.com", STORE, "Librerías independientes de España", "Español", WEB, "robots.txt lo prohíbe", "Web operativa", "No",
      EXTERNAL, "La consulta de existencias por programa es para librerías asociadas.", search="https://www.todostuslibros.com/busquedas?keyword={q}", comics=True),
    E("Agapea", "https://www.agapea.com", STORE, "Libros en español", "Español", WEB, "Sin API ni canal", "Web operativa", "No", EXTERNAL, "Sólo ofrece páginas web.",
      search="https://www.agapea.com/buscar/buscador.php?texto={q}", comics=True),
    E("Lektu", "https://lektu.com", STORE, "Libros y cómics sin DRM", "Español", WEB, "—", "La página de búsqueda ya no responde como tienda", "No", PENDING,
      "Hay que ver si el servicio continúa.", comics=True),
    E("Smashwords", "https://www.smashwords.com", STORE, "Autoedición", "Inglés", "Su canal Atom ya no existe (404)", "—", "Canal retirado", "No", EXTERNAL, "Se quedó sin canal público."),
    # ------------------------------------------------------------------ bibliotecas digitales
    E("Project Gutenberg", "https://www.gutenberg.org", LIBRARY, "Clásicos de dominio público", "Más de 60", "Catálogo OPDS", "Uso por programa mediante OPDS", "Funciona",
      "Sí: dominio público", INTEGRATED, source_id="gutenberg"),
    E("textos.info", "https://www.textos.info", LIBRARY, "Clásicos en español", "Español", "Catálogo OPDS", "Catálogo abierto", "Funciona", "Sí: dominio público o licencia libre", INTEGRATED,
      source_id="textosinfo"),
    E("Open Library", "https://openlibrary.org", LIBRARY, "Fichas de millones de libros", "Varios", "API oficial", "API abierta", "Funciona",
      "Sólo dominio público; los préstamos se abren en su web", INTEGRATED, source_id="openlibrary"),
    E("Internet Archive · Libros", "https://archive.org/details/texts", LIBRARY, "Libros digitalizados", "Varios", "API oficial", "API abierta", "Funciona",
      "Sólo escaneos anteriores a 1931 de bibliotecas o marcados como dominio público", INTEGRATED,
      "Las licencias que declaran los usuarios no son fiables: esas obras quedan pendientes de verificar.", "ia_books"),
    E("Internet Archive · Cómics", "https://archive.org/details/comics", LIBRARY, "Cómics antiguos", "Varios", "API oficial", "API abierta", "Funciona", "Sólo dominio público comprobable",
      INTEGRATED, source_id="ia_comics", books=False, comics=True),
    E("Standard Ebooks", "https://standardebooks.org", LIBRARY, "Clásicos muy cuidados", "Inglés", "Canal Atom de novedades", "El catálogo OPDS completo es para mecenas (401)", "Funciona, con límites",
      "En su web", INTEGRATED, source_id="standardebooks"),
    E("Wikisource", "https://es.wikisource.org", LIBRARY, "Textos libres", "Español y otros", "API de MediaWiki y WS Export", "Pide identificar a quien la usa con un contacto",
      "Necesita configuración", "Sí: licencia libre", INTEGRATED, source_id="wikisource"),
    E("Biblioteca Virtual Miguel de Cervantes", "https://www.cervantesvirtual.com", LIBRARY, "Literatura hispánica", "Español, catalán, gallego", "Punto SPARQL de datos abiertos",
      "Datos abiertos; la web bloquea programas", "Funciona", "No: se lee en su web", INTEGRATED, source_id="cervantes"),
    E("Europeana", "https://www.europeana.eu/es", LIBRARY, "Fondos de bibliotecas europeas", "Varios", "API oficial", "Pide una clave gratuita", "Necesita tu clave gratuita",
      "No: se lee en cada biblioteca", INTEGRATED, "Comprobada con la clave pública de demostración, que no sirve para uso normal.", "europeana"),
    E("HathiTrust", "https://www.hathitrust.org", LIBRARY, "Bibliotecas universitarias", "Varios", "Bibliographic API, sólo por identificador", "Su buscador bloquea programas",
      "Funciona, sólo por ISBN", "No: se lee en su web", INTEGRATED, source_id="hathitrust"),
    E("Ebooks libres et gratuits", "https://www.ebooksgratuits.com", LIBRARY, "Clásicos en francés", "Francés", "Catálogo OPDS", "Catálogo abierto", "Funciona", "Sí: dominio público", INTEGRATED,
      source_id="ebooksgratuits"),
    E("Aozora Bunko", "https://www.aozora.gr.jp", LIBRARY, "Clásicos japoneses", "Japonés", "Índice público", "Dominio público en Japón", "Funciona", "Sí", INTEGRATED, source_id="aozora"),
    E("Biblioteca Digital Hispánica", "https://bdh.bne.es", LIBRARY, "Fondos de la BNE", "Español", WEB, "Responde 403", "Bloquea programas", "En su web", EXTERNAL,
      "Parte de sus fondos aparece en Europeana."),
    E("Hispana", "https://hispana.mcu.es", LIBRARY, "Colecciones digitales de España", "Español y otras", "OAI-PMH (recolección, sin búsqueda)", "Datos abiertos", "Web operativa", "En cada biblioteca",
      EXTERNAL, "Su protocolo no permite buscar. Sus fondos llegan por Europeana."),
    E("Galiciana", "https://biblioteca.galiciana.gal", LIBRARY, "Patrimonio de Galicia", "Gallego, español", WEB, "—", "Web operativa", "En su web", EXTERNAL),
    E("Biblioteca Digital del Patrimonio Iberoamericano", "http://www.iberoamericadigital.net", LIBRARY, "Bibliotecas nacionales iberoamericanas", "Español, portugués", WEB, "—",
      "No responde", "En su web", PENDING, "Su dominio no se pudo localizar en la última comprobación."),
    E("eBiblio", "https://www.ebiblio.es", LIBRARY, "Préstamo digital público en España", "Español", WEB, "Préstamo con carné", "Certificado de seguridad no válido al comprobarla",
      "No: préstamo con DRM", EXTERNAL, "Es un servicio de préstamo: hay que usar su aplicación y tu carné."),
    E("Gallica", "https://gallica.bnf.fr", LIBRARY, "Fondos de la BnF", "Francés", "SRU documentado, pero responde 403", "—", "Bloquea programas", "En su web", EXTERNAL, comics=True),
    E("Library of Congress", "https://www.loc.gov/books/", LIBRARY, "Fondos digitalizados", "Inglés", "API JSON documentada, pero responde 403", "—", "Bloquea programas", "En su web", EXTERNAL,
      search="https://www.loc.gov/books/?q={q}"),
    E("Faded Page", "https://www.fadedpage.com", LIBRARY, "Dominio público de Canadá", "Inglés", "Sólo web", "Los plazos de Canadá difieren de los de la UE", "Web operativa", "En su web", EXTERNAL,
      "Obras que en Europa pueden seguir protegidas.", search="https://www.fadedpage.com/csearch.php?title={q}"),
    E("Project Gutenberg Australia", "https://gutenberg.net.au", LIBRARY, "Dominio público de Australia", "Inglés", "Sólo web", "Los plazos difieren de los de la UE", "Web operativa", "En su web",
      EXTERNAL),
    E("The Online Books Page", "https://onlinebooks.library.upenn.edu", LIBRARY, "Índice de libros gratuitos", "Inglés", "Web y canal RSS de novedades", "robots.txt pide espera", "Web operativa",
      "En cada sitio", EXTERNAL, search="https://onlinebooks.library.upenn.edu/webbin/book/search?tmode=words&title={q}"),
    E("Liber Liber", "https://liberliber.it", LIBRARY, "Clásicos en italiano", "Italiano", "Sólo web", "—", "Web operativa", "En su web", EXTERNAL),
    E("Project Runeberg", "https://runeberg.org", LIBRARY, "Clásicos nórdicos", "Sueco y otros", "Sólo web", "—", "Web operativa", "En su web", EXTERNAL),
    E("Ciudad Seva", "https://ciudadseva.com", LIBRARY, "Cuentos en español", "Español", "Sólo web", "Mezcla dominio público y obras protegidas", "Web operativa", "No", EXTERNAL,
      search="https://ciudadseva.com/?s={q}"),
    E("Feedbooks", "https://www.feedbooks.com", LIBRARY, "Dominio público y venta", "Varios", "OPDS", "robots.txt prohíbe todo acceso", "No permitido", "En su web", EXTERNAL),
    E("Elejandría", "https://www.elejandria.com", LIBRARY, "Clásicos en español", "Español", "Sólo web", "robots.txt lo prohíbe", "Web operativa", "En su web", EXTERNAL),
    E("ManyBooks", "https://manybooks.net", LIBRARY, "Clásicos y autoedición", "Inglés", "Sólo web", "Responde 403", "Bloquea programas", "En su web", EXTERNAL),
    E("Freeditorial", "https://freeditorial.com", LIBRARY, "Clásicos", "Español", "—", "—", "No responde (dominio sin localizar)", "—", DISCARDED, "El sitio no existe en la última comprobación."),
    # ------------------------------------------------------------------ repositorios
    E("Unglue.it", "https://unglue.it", REPO, "Libros con licencia abierta", "Inglés y otros", "Catálogo OPDS", "Catálogo abierto", "Funciona", "Sí: licencia Creative Commons", INTEGRATED,
      source_id="unglue"),
    E("Open Textbook Library", "https://open.umn.edu/opentextbooks", REPO, "Manuales universitarios", "Inglés", "Listado JSON", "Público; pide pocas consultas", "Funciona",
      "Sí, si enlaza el archivo", INTEGRATED, source_id="opentextbooks"),
    E("OpenStax", "https://openstax.org", REPO, "Libros de texto", "Inglés, español", "API pública de su catálogo", "Creative Commons", "Funciona", "Sí: PDF", INTEGRATED, source_id="openstax"),
    E("DOAB y OAPEN", "https://directory.doabooks.org", REPO, "Libros académicos abiertos", "Varios", "API REST, que rechaza esta conexión (403)", "Datos abiertos", "No accesible", "Sí, en su web",
      PENDING, "Muchos de sus libros llegan por Unglue.it."),
    E("SciELO Livros", "https://books.scielo.org", REPO, "Libros académicos", "Portugués, español", "Sólo web", "robots.txt sólo admite grandes buscadores", "No permitido", "En su web", EXTERNAL),
    E("Zenodo", "https://zenodo.org", REPO, "Publicaciones científicas", "Varios", "API", "robots.txt no admite su uso general", "No integrada", "En su web", DISCARDED, "Apenas contiene libros."),
    E("The Anarchist Library", "https://theanarchistlibrary.org", REPO, "Ensayo político", "Inglés", "Catálogo OPDS", "Licencias diversas", "Funciona", "Según cada texto", PENDING,
      "Se puede añadir como fuente OPDS propia: no declara la licencia de cada obra."),
    E("Registro de catálogos OPDS (Thorium)", "https://thorium.edrlab.org", REPO, "Directorio de bibliotecas con OPDS", "Varios", "API del registro", "Público", "Funciona", "Según cada catálogo",
      INTEGRATED, "Se usa para descubrir catálogos nuevos, no como fuente de libros."),
    # ------------------------------------------------------------------ catálogos
    E("Goodreads", "https://www.goodreads.com", CATALOG, "Reseñas y ediciones", "Varios", "API cerrada", "robots.txt lo prohíbe", "Web operativa", "No", EXTERNAL,
      search="https://www.goodreads.com/search?q={q}", comics=True),
    E("LibraryThing", "https://www.librarything.com", CATALOG, "Reseñas y ediciones", "Varios", WEB, "Responde 403", "Bloquea programas", "No", EXTERNAL),
    E("Inventaire", "https://inventaire.io", CATALOG, "Fichas de Wikidata", "Varios", "API abierta", "Datos abiertos", "Funciona", "No", PENDING, "Repite lo que ya da Open Library.",
      search="https://inventaire.io/search?q={q}"),
    E("Comic Vine, ISBNdb, DPLA, Hardcover", "https://comicvine.gamespot.com", CATALOG, "Fichas", "Inglés", "API con clave", "Alta obligatoria; ISBNdb es de pago", "Sin comprobar", "No", PENDING,
      "Hace falta una cuenta para probarlas.", comics=True),
    # ------------------------------------------------------------------ cómic
    E("Grand Comics Database", "https://www.comics.org", COMIC, "Fichas de series y números", "Varios", "API pública", "Datos CC BY-SA", "Funciona", "No", INTEGRATED, source_id="gcd", books=False,
      comics=True),
    E("AniList", "https://anilist.co", COMIC, "Fichas de manga y novela ligera", "Japonés, inglés", "API GraphQL", "Uso no comercial", "Funciona", "No", INTEGRATED, source_id="anilist", comics=True),
    E("Pepper&Carrot", "https://www.peppercarrot.com", COMIC, "Webcómic libre", "Más de 40", "Datos publicados por su autor", "CC BY", "Funciona", "Sí", INTEGRATED, source_id="peppercarrot",
      books=False, comics=True),
    E("Tebeosfera", "https://www.tebeosfera.com", COMIC, "Catálogo del tebeo español", "Español", WEB, "No entrega contenido a los programas", "Web operativa", "No", EXTERNAL,
      "La mejor referencia del cómic español, pero sólo se consulta en su web.", books=False, comics=True),
    E("Digital Comic Museum", "https://digitalcomicmuseum.com", COMIC, "Cómics de dominio público", "Inglés", WEB, "Responde 403; descarga con cuenta", "Bloquea programas", "En su web, con cuenta", EXTERNAL,
      books=False, comics=True),
    E("Comic Book Plus", "https://comicbookplus.com", COMIC, "Cómics de dominio público", "Inglés", WEB, "Responde 403", "Bloquea programas", "En su web", EXTERNAL, books=False, comics=True),
    E("GlobalComix", "https://globalcomix.com", COMIC, "Cómic digital oficial", "Inglés", "Sólo web", "Lectura gratuita y de pago", "Web operativa", "No", EXTERNAL,
      search="https://globalcomix.com/browse?q={q}", books=False, comics=True),
    E("itch.io", "https://itch.io/comics", COMIC, "Cómic independiente", "Varios", "Sólo web", "Lo decide cada autor", "Web operativa", "En su web", EXTERNAL, books=False, comics=True),
    E("WEBTOON, Tapas, J-Novel Club", "https://www.webtoons.com/es/", COMIC, "Lectura oficial en línea", "Varios", WEB, "robots.txt lo prohíbe", "Webs operativas", "No", EXTERNAL, books=False, comics=True),
    E("MangaDex", "https://mangadex.org", COMIC, "Traducciones de aficionados", "Varios", "API", "Aloja obras sin autorización de sus editoriales", "Funciona", "No", DISCARDED,
      "Su contenido no está autorizado.", books=False, comics=True),
    # ------------------------------------------------------------------ comunidades
    E("Lemmy", "https://lemmy.world/c/books", COMMUNITY, "Comunidades de libros y cómics", "Inglés, algo de español", "API pública", "Público, sin cuenta", "Funciona", "Nunca directa: enlaces por verificar",
      INTEGRATED, "Sirve también para descubrir comunidades.", "lemmy", comics=True),
    E("Foro ¡¡Ábrete libro!!", "https://www.abretelibro.com/foro/", COMMUNITY, "Foro literario", "Español", "Canal Atom", "robots.txt prohíbe su buscador", "Funciona, sólo lo reciente", "No", INTEGRATED,
      source_id="abretelibro"),
    E("MobileRead", "https://www.mobileread.com/forums/", COMMUNITY, "Foro de libros electrónicos", "Inglés", "Canal RSS", "robots.txt prohíbe su buscador", "Funciona, sólo lo reciente", "En el foro", INTEGRATED,
      source_id="mobileread"),
    E("Reddit", "https://www.reddit.com/r/libros/", COMMUNITY, "Foros de lectura", "Varios", "API con cuenta y aprobación", "robots.txt prohíbe todo acceso", "No permitido", "No", EXTERNAL, comics=True),
    E("Mediavida y Vandal", "https://www.mediavida.com/foro/libros-comics", COMMUNITY, "Foros generales", "Español", WEB, "Verificación contra robots; sin canal", "Bloquean programas", "No", EXTERNAL,
      comics=True),
    E("Mastodon", "https://mastodon.social/tags/libros", COMMUNITY, "Etiquetas como #libros", "Varios", "API pública por etiqueta", "Pública", "Funciona", "No", PENDING,
      "Sin cuenta sólo se puede leer una etiqueta, no buscar un título."),
    E("Canales públicos de Telegram", "https://telegram.org/faq_channels/es", TELEGRAM, "Publicaciones de canales", "Varios", "Vista previa web t.me/s/…", "Sólo canales públicos, sin cuenta", "Funciona",
      "Nunca", INTEGRATED, "Telegram no tiene buscador público. Se miraron unos 45 nombres de editoriales y bibliotecas: ninguno era un canal oficial de libros activo, así que no se incluye ninguno.",
      "telegram", comics=True),
]


def external(books: bool = True, comics: bool = True) -> list[Entry]:
    """Webs donde seguir buscando a mano. Las que no responden o no convienen quedan fuera."""
    return [e for e in ENTRIES if e.decision == EXTERNAL and (books and e.books or comics and e.comics)]
