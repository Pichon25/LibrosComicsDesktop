# Fuentes: cómo añadir las tuyas

Hay tres formas de añadir una fuente. Las dos primeras no ejecutan código.

1. **Desde la aplicación**: *Fuentes → Añadir fuente…*
2. **Con un archivo JSON o YAML** en `%LOCALAPPDATA%\LibrosComicsDesktop\plugins`, y después *Fuentes → Recargar*.
3. **Con un conector en Python** en esa misma carpeta (ver el [final](#conectores-en-python)).

En [`plugins/`](../plugins) hay un ejemplo de cada tipo.

## Archivo de fuente

```json
{
  "id": "mi_catalogo",
  "name": "Mi catálogo OPDS",
  "type": "opds",
  "url": "https://ejemplo.org/opds",
  "languages": ["es"],
  "content_types": ["book", "comic"],
  "license": "open"
}
```

| Campo | Obligatorio | Qué es |
|---|---|---|
| `name` | Sí | Nombre que verás en la aplicación |
| `type` | Sí | `opds` (OPDS 1.x o 2.0), `feed` (RSS o Atom), `index` (índice propio) o `folder` (carpeta con archivos) |
| `url` | En `opds` y `feed` | Dirección `http(s)` del catálogo. En `index`, la del índice si está en la web |
| `path` | En `folder` | Carpeta o índice de tu equipo. Si es relativa, no puede salir de la carpeta del archivo |
| `id` | No | Identificador único: minúsculas, números, `-` y `_`. Si falta, se deduce del nombre |
| `languages` | No | Códigos como `es`, `en`, `fr`, `ja`. Por defecto, `es` |
| `content_types` | No | `book`, `comic`, `graphic_novel`, `integral`, `collection`. Por defecto, `book` |
| `license` | No | `public_domain`, `open` (por defecto), `declared` (sólo se descarga lo que declara dominio público o licencia Creative Commons) o `external` (sólo enlaces a la web oficial, sin descargas) |
| `start` | No | Lista que se muestra cuando no hay búsqueda |
| `search` | No | Dirección de búsqueda con `{searchTerms}`. Si falta, se intenta leer del catálogo OPDS |
| `homepage`, `description`, `author`, `version`, `limitations` | No | Información para la pantalla *Fuentes* |

Un campo desconocido o mal escrito se rechaza con un mensaje que dice cuál es y qué se admite.

## Índice propio

Un índice es una lista de obras en JSON o YAML. Se puede añadir tal cual, sin escribir además un archivo de fuente.

```yaml
name: Mis cómics
items:
  - title: Aventura en la isla          # obligatorio
    author: [Autora, Dibujante]
    language: es
    series: Aventuras
    number: 1
    year: "1924"
    content_type: comic
    cover: portadas/isla.jpg            # relativa a la carpeta del índice, o http(s)
    access: public                      # public | open | borrowable
    files:
      - url: comics/isla.cbz
```

- Otros campos: `id`, `description`, `publisher`, `isbn`, `subjects`, `volume`, `url` (página de la obra).
- Una obra con `access: borrowable` se muestra como **préstamo** y nunca se descarga.
- Archivos admitidos: EPUB, KEPUB, PDF, CBZ, CBR, CB7 y TXT.
- **Paquete de metadatos**: un ZIP con `indice.json` o `indice.yaml` en la raíz y las portadas dentro.
- Límites: 20 MB y 50 000 obras.

Los archivos declarativos **sólo contienen datos**: el YAML se lee en modo seguro, no se ejecuta nada y las rutas que
salen de la carpeta del índice se rechazan.

## Conectores en Python

Un conector `.py` es un programa con tus mismos permisos, así que la aplicación **no lo ejecuta hasta que lo
autorizas** en *Fuentes*. La autorización vale para ese contenido exacto: si el archivo cambia, se vuelve a pedir.
Autoriza sólo archivos cuyo origen conozcas.

Parte de [`plugins/_plantilla_fuente.py`](../plugins/_plantilla_fuente.py). Los archivos que empiezan por `_` se
ignoran. Un conector que falla no impide abrir la aplicación: el error aparece en *Fuentes*.

Una fuente describe además cómo se la puede usar. La aplicación lo enseña en *Fuentes* y lo tiene en cuenta al buscar:

| Atributo | Qué es |
|---|---|
| `kind` | Tipo de fuente: `library`, `store`, `catalog`, `repository`, `community` o `telegram` |
| `search_fields` | Campos que entiende: `title`, `author`, `isbn`, `publisher`, `series`, `number`… Los recibe en `filters["fields"]` |
| `free_text` | `False` si no admite buscar cualquier texto |
| `has_covers` | Si ofrece portadas |
| `auth` | Qué cuenta o clave necesita |
| `download_terms` | En qué condiciones permite descargar |
| `probe` | Búsqueda de prueba que usa *Comprobar* |
| `config_fields` | Ajustes que rellena quien usa la aplicación. Los de tipo `secret` se guardan cifrados con Windows |

Cada obra declara su disponibilidad en `extra["access"]`. Sólo `ACCESS_PUBLIC` y `ACCESS_OPEN` muestran el botón de
descarga. Ante la duda usa `ACCESS_PENDING`. Un archivo puede definir `SOURCES = [...]` si contiene varias fuentes.

## Fuentes descubiertas

*Fuentes → Descubiertas* busca catálogos OPDS y comunidades de Lemmy, y analiza la dirección que le des. Nada de lo que
aparece ahí se usa hasta que pulsas *Validar y activar*, que hace una consulta de prueba real. Las webs que sólo se
pueden abrir en el navegador se guardan como enlace.

La lista de webs estudiadas y el motivo de cada decisión están en [FUENTES_INVESTIGADAS.md](FUENTES_INVESTIGADAS.md).

## Qué no se admite

Ninguna fuente debe eludir DRM, préstamos, inicios de sesión, muros de pago ni verificaciones contra robots. Añade
sólo catálogos a los que tengas derecho a acceder.
