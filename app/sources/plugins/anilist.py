"""AniList (https://docs.anilist.co): fichas de manga, novelas ligeras, manhwa y manhua por su API pública.

Muestra enlaces a editoriales y lectores oficiales. No ofrece capítulos y se excluye el contenido para adultos.
"""
from __future__ import annotations

from app.sources.base import (ACCESS_NONE, CAP_CATALOG, CAP_EXTERNAL, CT_BOOK, CT_COMIC, KIND_CATALOG, SearchPage, Source, SourceEmpty, SourceWork)
from app.sources.opds import strip_html

API = "https://graphql.anilist.co"
MEDIA = """id title{romaji english native} synonyms format status volumes startDate{year} siteUrl coverImage{large} description(asHtml:false) genres
countryOfOrigin staff(perPage:8){edges{role node{name{full}}}} externalLinks{site url type language}"""
SIZE = 25
GENRES = {"accion": "Action", "aventura": "Adventure", "comedia": "Comedy", "fantasia": "Fantasy", "terror": "Horror", "horror": "Horror",
          "misterio": "Mystery", "romance": "Romance", "ciencia ficcion": "Sci-Fi", "psicologico": "Psychological", "deportes": "Sports"}
KINDS = {"MANGA": "Manga", "NOVEL": "Novela ligera", "ONE_SHOT": "Historia corta"}


class AniList(Source):
    id, name, kind = "anilist", "AniList · Manga y novelas ligeras", KIND_CATALOG
    homepage = "https://anilist.co/search/manga"
    languages = ("ja", "en")
    content_types = (CT_COMIC, CT_BOOK)
    capabilities = (CAP_CATALOG, CAP_EXTERNAL)
    search_fields = ("genre",)
    min_interval = 1.0
    description = "Fichas de manga, novela ligera, manhwa y manhua, con enlaces a sus editoriales y lectores oficiales."
    access_method = "API pública GraphQL de AniList"
    limitations = ("Sólo fichas: los capítulos se leen o se compran en los enlaces oficiales.", "Las sinopsis están en inglés.",
                   "Los géneros se buscan en inglés; se traducen los más comunes.")
    terms_note = "API pública de uso no comercial, con un límite de consultas por minuto."

    def _post(self, query: str, variables: dict) -> dict:
        r = self.http.request("POST", API, json_body={"query": query, "variables": variables}).json()
        if not r.get("data"):
            raise SourceEmpty("AniList no devolvió datos.")
        return r["data"]

    def _work(self, d: dict) -> SourceWork:
        t = d["title"]
        people = [e["node"]["name"]["full"] for e in (d.get("staff") or {}).get("edges") or [] if any(k in e["role"] for k in ("Story", "Art", "Creator"))]
        links = [(f"{x['site']}{' · ' + x['language'] if x.get('language') else ''}", x["url"]) for x in d.get("externalLinks") or [] if x.get("url")]
        return SourceWork(self.id, str(d["id"]), t.get("english") or t.get("romaji") or t.get("native"), strip_html(d.get("description")),
                          ", ".join(dict.fromkeys(people)) or None, genres=(d.get("genres") or [])[:8], cover=(d.get("coverImage") or {}).get("large"),
                          alt_title=t.get("romaji") if t.get("english") else t.get("native"), url=d.get("siteUrl"),
                          extra={"access": ACCESS_NONE, "year": (d.get("startDate") or {}).get("year"), "content_type": CT_BOOK if d.get("format") == "NOVEL" else CT_COMIC,
                                 "form_name": KINDS.get(d.get("format")), "volumes": d.get("volumes"), "official": links[:8],
                                 "names": [x for x in (t.get("romaji"), t.get("native"), *(d.get("synonyms") or [])) if x][:12]})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        from app.utils.text import normalize_name
        genre = ((filters or {}).get("fields") or {}).get("genre")
        genre = GENRES.get(normalize_name(genre), genre.title()) if genre else None
        args = {"s": query.strip() or None, "g": genre, "p": page}
        decl = [n for k, n in (("s", "$s:String"), ("g", "$g:String")) if args[k]] + ["$p:Int"]
        use = [n for k, n in (("s", "search:$s"), ("g", "genre:$g")) if args[k]] + ([] if args["s"] else ["sort:POPULARITY_DESC"])
        d = self._post(f"query({','.join(decl)}){{Page(page:$p,perPage:{SIZE}){{pageInfo{{hasNextPage}} media(type:MANGA,isAdult:false,{','.join(use)})"
                       f"{{{MEDIA}}}}}}}", {k: v for k, v in args.items() if v})["Page"]
        return SearchPage([self._work(x) for x in d["media"]], page, bool(d["pageInfo"]["hasNextPage"]))

    def get_work(self, key: str) -> SourceWork:
        return self._work(self._post(f"query($i:Int){{Media(id:$i){{{MEDIA}}}}}", {"i": int(key)})["Media"])


SOURCE = AniList()
