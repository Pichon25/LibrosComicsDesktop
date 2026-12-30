"""Acceso a datos. Los servicios y la interfaz no escriben SQL: pasan por estos repositorios."""
from __future__ import annotations

import json
import time
from pathlib import Path

from app.database.db import Database
from app.database.models import FORMS, Group, Work, WorkFile
from app.utils.text import normalize_name, sort_title

WORK_COLUMNS = {"media", "form", "title", "subtitle", "description", "language", "pub_date", "isbn", "volume",
                "number", "status", "favorite", "direction", "cover", "cover_custom", "source_id", "source_key",
                "source_url", "opened_at"}


class SettingsRepo:
    def __init__(self, db: Database, defaults: dict):
        self.db, self.defaults = db, defaults

    def get(self, key: str, default=None):
        v = self.db.scalar("SELECT value FROM settings WHERE key = ?", (key,))
        if v is None:
            return self.defaults.get(key, default)
        return json.loads(v)

    def set(self, key: str, value) -> None:
        self.db.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                        (key, json.dumps(value, ensure_ascii=False)))


class WorkRepo:
    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------ lectura
    @staticmethod
    def _file(r) -> WorkFile:
        return WorkFile(r["id"], r["work_id"], r["path"], r["format"], r["size"], r["mtime"], r["sha256"], r["pages"],
                        bool(r["managed"]), json.loads(r["page_order"]) if r["page_order"] else None)

    def _load(self, where: str = "", args=()) -> list[Work]:
        """Carga obras con sus relaciones en un número fijo de consultas (no una por obra)."""
        rows = self.db.query("SELECT w.*, p.name AS publisher, COALESCE(g.fraction, 0) AS fraction FROM works w "
                             "LEFT JOIN publishers p ON p.id = w.publisher_id "
                             f"LEFT JOIN progress g ON g.work_id = w.id {where}", args)
        works: dict[int, Work] = {}
        for r in rows:
            works[r["id"]] = Work(
                r["id"], r["media"], r["form"], r["title"], r["sort_title"], r["subtitle"], r["description"],
                r["language"], r["publisher"], r["pub_date"], r["isbn"], r["volume"], r["number"], r["status"],
                bool(r["favorite"]), r["direction"], r["cover"], bool(r["cover_custom"]), r["source_id"],
                r["source_key"], r["source_url"], json.loads(r["extra"]), r["added_at"], r["updated_at"],
                r["opened_at"], r["fraction"])
        if not works:
            return []
        # Con pocas obras se filtra por id; con muchas es más barato leer las tablas enteras
        few = len(works) <= 500
        marks = ",".join("?" * len(works)) if few else ""
        ids = list(works) if few else []

        def cond(col):
            return f"WHERE {col} IN ({marks})" if few else ""

        for r in self.db.query(f"SELECT wp.work_id, wp.role, p.name FROM work_people wp JOIN people p "
                               f"ON p.id = wp.person_id {cond('wp.work_id')} ORDER BY wp.position", ids):
            if r[0] in works:
                works[r[0]].people.append((r[1], r[2]))
        for r in self.db.query(f"SELECT wt.work_id, t.name FROM work_tags wt JOIN tags t ON t.id = wt.tag_id "
                               f"{cond('wt.work_id')} ORDER BY t.name", ids):
            if r[0] in works:
                works[r[0]].tags.append(r[1])
        for r in self.db.query(f"SELECT * FROM files {cond('work_id')} ORDER BY id", ids):
            if r["work_id"] in works:
                works[r["work_id"]].files.append(self._file(r))
        for r in self.db.query(f"SELECT gw.work_id, g.id, g.kind, g.name FROM group_works gw JOIN groups g "
                               f"ON g.id = gw.group_id {cond('gw.work_id')} ORDER BY g.name", ids):
            if r[0] in works:
                works[r[0]].groups.append((r[1], r[2], r[3]))
        return list(works.values())

    def get(self, work_id: int) -> Work | None:
        r = self._load("WHERE w.id = ?", (work_id,))
        return r[0] if r else None

    def many(self, ids: list[int]) -> list[Work]:
        """Obras en el mismo orden que ``ids``."""
        if not ids:
            return []
        got = {w.id: w for w in self._load(f"WHERE w.id IN ({','.join('?' * len(ids))})", ids)}
        return [got[i] for i in ids if i in got]

    def all(self, media: str | None = None) -> list[Work]:
        return self._load("WHERE w.media = ? ORDER BY w.sort_title" if media else "ORDER BY w.sort_title",
                          (media,) if media else ())

    def in_group(self, group_id: int) -> list[Work]:
        return self._load("JOIN group_works gx ON gx.work_id = w.id WHERE gx.group_id = ? "
                          "ORDER BY gx.position, w.volume, w.number, w.sort_title", (group_id,))

    def recent(self, limit: int = 12) -> list[Work]:
        return self._load("ORDER BY w.added_at DESC, w.id DESC LIMIT ?", (limit,))

    def continue_reading(self, limit: int = 12) -> list[Work]:
        return self._load("WHERE w.status = 'reading' ORDER BY COALESCE(w.opened_at, 0) DESC LIMIT ?", (limit,))

    def by_source(self, source_id: str, key: str) -> Work | None:
        r = self._load("WHERE w.source_id = ? AND w.source_key = ?", (source_id, key))
        return r[0] if r else None

    def count(self, media: str | None = None) -> int:
        return self.db.scalar("SELECT COUNT(*) FROM works" + (" WHERE media = ?" if media else ""),
                              (media,) if media else ())

    # ------------------------------------------------------------------ escritura
    def create(self, media: str, form: str, title: str, **fields) -> int:
        now = time.time()
        if form not in FORMS or FORMS[form][0] != media:
            raise ValueError(f"Tipo de obra no válido: {media}/{form}")
        with self.db.tx() as c:
            wid = c.execute("INSERT INTO works (media, form, title, sort_title, added_at, updated_at) "
                            "VALUES (?, ?, ?, ?, ?, ?)", (media, form, title, sort_title(title), now, now)).lastrowid
            self.update(wid, **fields)
        return wid

    def update(self, work_id: int, **fields) -> None:
        """Actualiza columnas y relaciones: ``publisher``, ``people`` [(rol, nombre)], ``tags``, ``extra`` (se mezcla)."""
        with self.db.tx() as c:
            sets, args = ["updated_at = ?"], [time.time()]
            for k, v in fields.items():
                if k in WORK_COLUMNS:
                    sets.append(f"{k} = ?")
                    args.append(int(v) if isinstance(v, bool) else v)
                elif k not in ("publisher", "people", "tags", "extra"):
                    raise KeyError(f"Campo desconocido: {k}")
            if "title" in fields:
                sets.append("sort_title = ?")
                args.append(sort_title(fields["title"]))
            if "publisher" in fields:
                sets.append("publisher_id = ?")
                args.append(self._named(c, "publishers", fields["publisher"]))
            if "extra" in fields:
                cur = json.loads(c.execute("SELECT extra FROM works WHERE id = ?", (work_id,)).fetchone()[0])
                cur.update(fields["extra"])
                sets.append("extra = ?")
                args.append(json.dumps({k: v for k, v in cur.items() if v is not None}, ensure_ascii=False))
            c.execute(f"UPDATE works SET {', '.join(sets)} WHERE id = ?", (*args, work_id))
            if "people" in fields:
                c.execute("DELETE FROM work_people WHERE work_id = ?", (work_id,))
                for i, (role, name) in enumerate(fields["people"]):
                    pid = self._named(c, "people", name)
                    if pid:
                        c.execute("INSERT OR IGNORE INTO work_people VALUES (?, ?, ?, ?)", (work_id, pid, role, i))
                c.execute("DELETE FROM people WHERE id NOT IN (SELECT person_id FROM work_people)")
            if "tags" in fields:
                c.execute("DELETE FROM work_tags WHERE work_id = ?", (work_id,))
                for name in fields["tags"]:
                    tid = self._named(c, "tags", name)
                    if tid:
                        c.execute("INSERT OR IGNORE INTO work_tags VALUES (?, ?)", (work_id, tid))
                c.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM work_tags)")

    @staticmethod
    def _named(c, table: str, name: str | None) -> int | None:
        name = " ".join((name or "").split())
        if not name:
            return None
        norm = normalize_name(name) or name.casefold()
        r = c.execute(f"SELECT id FROM {table} WHERE norm = ?", (norm,)).fetchone()
        return r[0] if r else c.execute(f"INSERT INTO {table} (name, norm) VALUES (?, ?)", (name, norm)).lastrowid

    def delete(self, work_id: int) -> None:
        """Quita la obra de la biblioteca (sólo de la base de datos: los archivos no se tocan)."""
        self.db.execute("DELETE FROM works WHERE id = ?", (work_id,))

    # ------------------------------------------------------------------ archivos
    def add_file(self, work_id: int, path: str, fmt: str, **kw) -> int:
        with self.db.tx() as c:
            return c.execute("INSERT INTO files (work_id, path, format, size, mtime, sha256, pages, managed, added_at) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (work_id, str(path), fmt, kw.get("size", 0), kw.get("mtime"), kw.get("sha256"),
                              kw.get("pages", 0), int(kw.get("managed", False)), time.time())).lastrowid

    def file(self, file_id: int) -> WorkFile | None:
        r = self.db.one("SELECT * FROM files WHERE id = ?", (file_id,))
        return self._file(r) if r else None

    def file_by_path(self, path: str | Path) -> WorkFile | None:
        r = self.db.one("SELECT * FROM files WHERE path = ? COLLATE NOCASE", (str(path),))
        return self._file(r) if r else None

    def files_by_hash(self, sha: str) -> list[WorkFile]:
        return [self._file(r) for r in self.db.query("SELECT * FROM files WHERE sha256 = ?", (sha,))]

    def update_file(self, file_id: int, **kw) -> None:
        if "page_order" in kw:
            kw["page_order"] = json.dumps(kw["page_order"]) if kw["page_order"] else None
        assert set(kw) <= {"path", "size", "mtime", "sha256", "pages", "page_order", "work_id", "format"}
        self.db.execute(f"UPDATE files SET {', '.join(k + ' = ?' for k in kw)} WHERE id = ?", (*kw.values(), file_id))

    def remove_file(self, file_id: int) -> None:
        self.db.execute("DELETE FROM files WHERE id = ?", (file_id,))

    def merge(self, target: int, other: int) -> None:
        """Une dos obras (dos formatos de lo mismo): los archivos de ``other`` pasan a ``target``."""
        with self.db.tx() as c:
            c.execute("UPDATE files SET work_id = ? WHERE work_id = ?", (target, other))
            c.execute("UPDATE bookmarks SET work_id = ? WHERE work_id = ?", (target, other))
            c.execute("INSERT OR IGNORE INTO group_works SELECT group_id, ?, position FROM group_works "
                      "WHERE work_id = ?", (target, other))
            c.execute("INSERT OR IGNORE INTO progress SELECT ?, file_id, locator, fraction, updated_at FROM progress "
                      "WHERE work_id = ?", (target, other))
            c.execute("DELETE FROM works WHERE id = ?", (other,))

    # ------------------------------------------------------------------ valores para organizar y autocompletar
    def values(self, what: str) -> list[str]:
        table = {"people": "people", "publishers": "publishers", "tags": "tags"}[what]
        return [r[0] for r in self.db.query(f"SELECT name FROM {table} ORDER BY name COLLATE NOCASE")]

    def ignored_duplicates(self) -> set[tuple[int, int]]:
        return {(r[0], r[1]) for r in self.db.query("SELECT a, b FROM duplicate_ignored")}

    def ignore_duplicate(self, a: int, b: int) -> None:
        self.db.execute("INSERT OR IGNORE INTO duplicate_ignored VALUES (?, ?)", (min(a, b), max(a, b)))


class GroupRepo:
    def __init__(self, db: Database):
        self.db = db

    SQL = ("SELECT g.*, COUNT(w.id) AS n, SUM(w.status = 'finished') AS done, MIN(w.media) AS m1, MAX(w.media) AS m2 "
           "FROM groups g LEFT JOIN group_works gw ON gw.group_id = g.id LEFT JOIN works w ON w.id = gw.work_id ")

    @staticmethod
    def _group(r) -> Group:
        media = "" if not r["m1"] else (r["m1"] if r["m1"] == r["m2"] else "mixed")
        return Group(r["id"], r["kind"], r["name"], r["description"], r["cover"], bool(r["cover_custom"]),
                     r["parent_id"], json.loads(r["extra"]), r["n"], r["done"] or 0, media)

    def all(self, kind: str | None = None) -> list[Group]:
        w, a = ("WHERE g.kind = ? ", (kind,)) if kind else ("", ())
        return [self._group(r) for r in self.db.query(self.SQL + w + "GROUP BY g.id ORDER BY g.norm", a)]

    def get(self, gid: int) -> Group | None:
        r = self.db.one(self.SQL + "WHERE g.id = ? GROUP BY g.id", (gid,))
        return self._group(r) if r else None

    def children(self, gid: int) -> list[Group]:
        return [self._group(r) for r in self.db.query(self.SQL + "WHERE g.parent_id = ? GROUP BY g.id ORDER BY g.norm",
                                                      (gid,))]

    def ensure(self, kind: str, name: str) -> int:
        name = " ".join((name or "").split())
        if not name:
            raise ValueError("El nombre no puede estar vacío.")
        norm = normalize_name(name) or name.casefold()
        with self.db.tx() as c:
            r = c.execute("SELECT id FROM groups WHERE kind = ? AND norm = ?", (kind, norm)).fetchone()
            if r:
                return r[0]
            now = time.time()
            return c.execute("INSERT INTO groups (kind, name, norm, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                             (kind, name, norm, now, now)).lastrowid

    def update(self, gid: int, **kw) -> None:
        assert set(kw) <= {"name", "description", "cover", "cover_custom", "parent_id", "kind"}
        if "name" in kw:
            kw["name"] = " ".join(kw["name"].split())
            if not kw["name"]:
                raise ValueError("El nombre no puede estar vacío.")
            kw["norm"] = normalize_name(kw["name"]) or kw["name"].casefold()
        if kw.get("parent_id") is not None:
            p = kw["parent_id"]
            while p is not None:                      # evita ciclos (una saga dentro de sí misma)
                if p == gid:
                    raise ValueError("Una agrupación no puede contenerse a sí misma.")
                p = self.db.scalar("SELECT parent_id FROM groups WHERE id = ?", (p,))
        kw["updated_at"] = time.time()
        with self.db.tx() as c:
            if "norm" in kw:
                kind = kw.get("kind") or c.execute("SELECT kind FROM groups WHERE id = ?", (gid,)).fetchone()[0]
                if c.execute("SELECT 1 FROM groups WHERE kind = ? AND norm = ? AND id <> ?",
                             (kind, kw["norm"], gid)).fetchone():
                    raise ValueError(f"Ya existe otra agrupación llamada «{kw['name']}».")
            c.execute(f"UPDATE groups SET {', '.join(k + ' = ?' for k in kw)} WHERE id = ?", (*kw.values(), gid))

    def delete(self, gid: int) -> None:
        self.db.execute("DELETE FROM groups WHERE id = ?", (gid,))

    def add(self, gid: int, work_ids: list[int]) -> int:
        """Añade obras al final. Devuelve cuántas eran nuevas."""
        n = 0
        with self.db.tx() as c:
            pos = c.execute("SELECT COALESCE(MAX(position), 0) FROM group_works WHERE group_id = ?", (gid,)).fetchone()[0]
            for wid in work_ids:
                pos += 1
                n += c.execute("INSERT OR IGNORE INTO group_works VALUES (?, ?, ?)", (gid, wid, pos)).rowcount
        return n

    def remove(self, gid: int, work_ids: list[int]) -> None:
        with self.db.tx() as c:
            c.executemany("DELETE FROM group_works WHERE group_id = ? AND work_id = ?", [(gid, w) for w in work_ids])

    def reorder(self, gid: int, work_ids: list[int]) -> None:
        with self.db.tx() as c:
            c.executemany("UPDATE group_works SET position = ? WHERE group_id = ? AND work_id = ?",
                          [(i, gid, w) for i, w in enumerate(work_ids, 1)])

    def set_for_work(self, work_id: int, kind: str, names: list[str]) -> None:
        """Deja la obra exactamente en las agrupaciones ``names`` de ese tipo."""
        with self.db.tx() as c:
            keep = {self.ensure(kind, n) for n in names if n.strip()}
            cur = {r[0] for r in c.execute("SELECT gw.group_id FROM group_works gw JOIN groups g ON g.id = gw.group_id "
                                           "WHERE gw.work_id = ? AND g.kind = ?", (work_id, kind))}
            for g in cur - keep:
                self.remove(g, [work_id])
            for g in keep - cur:
                self.add(g, [work_id])
            if kind == "series":                      # una serie que se queda vacía al cambiar la obra ya no aporta nada
                for g in cur - keep:
                    c.execute("DELETE FROM groups WHERE id = ? AND cover_custom = 0 AND description IS NULL AND NOT "
                              "EXISTS (SELECT 1 FROM group_works WHERE group_id = ?)", (g, g))


class ReadingRepo:
    def __init__(self, db: Database):
        self.db = db

    def get(self, work_id: int) -> dict:
        r = self.db.one("SELECT * FROM progress WHERE work_id = ?", (work_id,))
        return {"file_id": r["file_id"], "locator": json.loads(r["locator"]), "fraction": r["fraction"]} if r else {}

    def save(self, work_id: int, file_id: int | None, locator: dict, fraction: float, finished: bool = False) -> None:
        now, fraction = time.time(), min(1.0, max(0.0, fraction))
        with self.db.tx() as c:
            c.execute("INSERT INTO progress VALUES (?, ?, ?, ?, ?) ON CONFLICT (work_id) DO UPDATE SET "
                      "file_id = excluded.file_id, locator = excluded.locator, fraction = excluded.fraction, "
                      "updated_at = excluded.updated_at", (work_id, file_id, json.dumps(locator), fraction, now))
            c.execute("UPDATE works SET opened_at = ?, status = CASE WHEN ? THEN 'finished' "
                      "WHEN status = 'finished' THEN status ELSE 'reading' END WHERE id = ?", (now, finished, work_id))

    def set_status(self, work_ids: list[int], status: str) -> None:
        with self.db.tx() as c:
            for w in work_ids:
                c.execute("UPDATE works SET status = ? WHERE id = ?", (status, w))
                if status in ("finished", "unread"):
                    f = 1.0 if status == "finished" else 0.0
                    c.execute("INSERT INTO progress (work_id, fraction, updated_at) VALUES (?, ?, ?) ON CONFLICT "
                              "(work_id) DO UPDATE SET fraction = excluded.fraction", (w, f, time.time()))
                if status == "unread":
                    c.execute("UPDATE progress SET locator = '{}' WHERE work_id = ?", (w,))

    def bookmarks(self, work_id: int) -> list[dict]:
        return [{"id": r["id"], "file_id": r["file_id"], "locator": json.loads(r["locator"]), "label": r["label"],
                 "created_at": r["created_at"]}
                for r in self.db.query("SELECT * FROM bookmarks WHERE work_id = ? ORDER BY created_at", (work_id,))]

    def add_bookmark(self, work_id: int, file_id: int | None, locator: dict, label: str) -> int:
        with self.db.tx() as c:
            return c.execute("INSERT INTO bookmarks (work_id, file_id, locator, label, created_at) VALUES (?,?,?,?,?)",
                             (work_id, file_id, json.dumps(locator), label, time.time())).lastrowid

    def remove_bookmark(self, bookmark_id: int) -> None:
        self.db.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))

    def log(self, work_id: int, started: float, seconds: float, a: float, b: float) -> None:
        if seconds >= 5:
            self.db.execute("INSERT INTO reading_log (work_id, started_at, seconds, from_fraction, to_fraction) "
                            "VALUES (?, ?, ?, ?, ?)", (work_id, started, seconds, a, b))

    def history(self, limit: int = 200) -> list[dict]:
        return [dict(r) for r in self.db.query(
            "SELECT l.*, w.title FROM reading_log l JOIN works w ON w.id = l.work_id ORDER BY l.started_at DESC LIMIT ?",
            (limit,))]

    def total_seconds(self, since: float = 0) -> float:
        return self.db.scalar("SELECT COALESCE(SUM(seconds), 0) FROM reading_log WHERE started_at >= ?", (since,))


class SourceStateRepo:
    def __init__(self, db: Database):
        self.db = db

    def get(self, sid: str) -> dict:
        r = self.db.one("SELECT * FROM sources WHERE id = ?", (sid,))
        return {**dict(r), "config": json.loads(r["config"])} if r else {}

    def save(self, sid: str, name: str, origin: str = "", **kw) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO sources (id, name, origin) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                      "name = excluded.name", (sid, name, origin))
            for k, v in kw.items():
                assert k in ("enabled", "config", "status", "last_error", "checked_at")
                c.execute(f"UPDATE sources SET {k} = ? WHERE id = ?",
                          (json.dumps(v, ensure_ascii=False) if k == "config" else v, sid))

    def user_sources(self) -> list[dict]:
        return [{"id": r["id"], "kind": r["kind"], "definition": json.loads(r["definition"])}
                for r in self.db.query("SELECT * FROM user_sources ORDER BY created_at")]

    def save_user_source(self, sid: str, kind: str, definition: dict) -> None:
        self.db.execute("INSERT INTO user_sources VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET kind = "
                        "excluded.kind, definition = excluded.definition",
                        (sid, kind, json.dumps(definition, ensure_ascii=False), time.time()))

    def delete_user_source(self, sid: str) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM user_sources WHERE id = ?", (sid,))
            c.execute("DELETE FROM sources WHERE id = ?", (sid,))


class DownloadRepo:
    ACTIVE = ("queued", "running", "interrupted")

    def __init__(self, db: Database):
        self.db = db
        db.execute("UPDATE downloads SET status = 'interrupted' WHERE status IN ('queued', 'running')")

    @staticmethod
    def _row(r) -> dict:
        return {**dict(r), "meta": json.loads(r["meta"])}

    def add(self, source_id: str, key: str, title: str, fmt: str, meta: dict) -> int:
        now = time.time()
        with self.db.tx() as c:
            r = c.execute("SELECT id FROM downloads WHERE source_id = ? AND work_key = ? AND format = ? AND status IN "
                          "('queued', 'running', 'interrupted', 'failed', 'cancelled')", (source_id, key, fmt)).fetchone()
            if r:
                c.execute("UPDATE downloads SET meta = ?, updated_at = ? WHERE id = ?",
                          (json.dumps(meta, ensure_ascii=False), now, r[0]))
                return r[0]
            return c.execute("INSERT INTO downloads (source_id, work_key, title, format, meta, created_at, updated_at) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (source_id, key, title, fmt, json.dumps(meta, ensure_ascii=False), now, now)).lastrowid

    def update(self, did: int, **kw) -> None:
        assert set(kw) <= {"status", "error", "bytes", "total", "work_id"}
        kw["updated_at"] = time.time()
        self.db.execute(f"UPDATE downloads SET {', '.join(k + ' = ?' for k in kw)} WHERE id = ?", (*kw.values(), did))

    def get(self, did: int) -> dict | None:
        r = self.db.one("SELECT * FROM downloads WHERE id = ?", (did,))
        return self._row(r) if r else None

    def all(self, limit: int = 300) -> list[dict]:
        return [self._row(r) for r in self.db.query("SELECT * FROM downloads ORDER BY id DESC LIMIT ?", (limit,))]

    def remove(self, did: int) -> None:
        self.db.execute("DELETE FROM downloads WHERE id = ? AND status <> 'running'", (did,))

    def clear_finished(self) -> None:
        self.db.execute("DELETE FROM downloads WHERE status IN ('done', 'cancelled')")


class TaskRepo:
    def __init__(self, db: Database):
        self.db = db
        db.execute("UPDATE tasks SET status = 'interrupted', finished_at = ? WHERE status = 'running'", (time.time(),))

    def start(self, kind: str, title: str) -> int:
        with self.db.tx() as c:
            return c.execute("INSERT INTO tasks (kind, title, status, started_at) VALUES (?, ?, 'running', ?)",
                             (kind, title, time.time())).lastrowid

    def finish(self, tid: int, status: str, message: str = "") -> None:
        self.db.execute("UPDATE tasks SET status = ?, message = ?, finished_at = ? WHERE id = ?",
                        (status, message, time.time(), tid))

    def recent(self, limit: int = 200) -> list[dict]:
        return [dict(r) for r in self.db.query("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,))]

    def clear(self) -> None:
        self.db.execute("DELETE FROM tasks WHERE status <> 'running'")


class OutputRepo:
    """Historial de conversiones, optimizaciones y exportaciones."""

    def __init__(self, db: Database):
        self.db = db

    def add(self, kind: str, title: str, fmt: str, path: str, size: int, source_bytes: int | None = None,
            work_ids: list[int] | None = None, notes: str = "") -> None:
        self.db.execute("INSERT INTO outputs (kind, title, format, path, source_bytes, bytes, work_ids, notes, "
                        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (kind, title, fmt, str(path), source_bytes, size, json.dumps(work_ids or []), notes, time.time()))

    def recent(self, kind: str | None = None, limit: int = 300) -> list[dict]:
        w, a = ("WHERE kind = ? ", (kind,)) if kind else ("", ())
        return [dict(r) for r in self.db.query(f"SELECT * FROM outputs {w}ORDER BY id DESC LIMIT ?", (*a, limit))]

    def clear(self) -> None:
        self.db.execute("DELETE FROM outputs")


class ProfileRepo:
    def __init__(self, db: Database):
        self.db = db

    def custom(self) -> dict[str, dict]:
        return {r[0]: json.loads(r[1]) for r in self.db.query("SELECT name, params FROM profiles ORDER BY name")}

    def save(self, name: str, params: dict) -> None:
        self.db.execute("INSERT INTO profiles VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET params = excluded.params",
                        (name, json.dumps(params)))

    def delete(self, name: str) -> None:
        self.db.execute("DELETE FROM profiles WHERE name = ?", (name,))
