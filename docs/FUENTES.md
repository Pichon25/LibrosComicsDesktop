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
| `license` | No | `public_domain`, `open` (por defecto) o `external` (sólo enlaces a la web oficial, sin descargas) |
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

## Qué no se admite

Ninguna fuente debe eludir DRM, préstamos, inicios de sesión, muros de pago ni verificaciones contra robots. Añade
sólo catálogos a los que tengas derecho a acceder.
