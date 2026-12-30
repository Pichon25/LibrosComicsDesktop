"""SQLite: conexión por hilo, transacciones y migraciones versionadas (``PRAGMA user_version``).

Para cambiar el esquema se AÑADE una migración al final de ``MIGRATIONS``; las publicadas no se tocan. Antes
de migrar una base de datos con contenido se guarda una copia (``biblioteca.db.vN.bak``).
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger(__name__)

V1 = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);

-- Obras: la unidad que se lee (un libro, un tomo, un número, un integral). Los campos comunes son columnas;
-- lo específico de cada tipo va en `extra` (JSON) para no imponer los mismos campos a todo.
CREATE TABLE publishers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, norm TEXT NOT NULL UNIQUE);
CREATE TABLE works (
    id INTEGER PRIMARY KEY,
    media TEXT NOT NULL CHECK (media IN ('book', 'comic')),
    form TEXT NOT NULL DEFAULT 'book',
    title TEXT NOT NULL,
    sort_title TEXT NOT NULL,
    subtitle TEXT, description TEXT, language TEXT,
    publisher_id INTEGER REFERENCES publishers(id) ON DELETE SET NULL,
    pub_date TEXT, isbn TEXT,
    volume REAL, number REAL,
    status TEXT NOT NULL DEFAULT 'unread',
    favorite INTEGER NOT NULL DEFAULT 0,
    direction TEXT NOT NULL DEFAULT 'ltr',
    cover TEXT, cover_custom INTEGER NOT NULL DEFAULT 0,
    source_id TEXT, source_key TEXT, source_url TEXT,
    extra TEXT NOT NULL DEFAULT '{}',
    added_at REAL NOT NULL, updated_at REAL NOT NULL, opened_at REAL
);
CREATE INDEX ix_works_sort ON works(media, sort_title);

-- Una obra puede tener varios archivos (EPUB y PDF del mismo libro). `managed` = copia dentro de la biblioteca.
CREATE TABLE files (
    id INTEGER PRIMARY KEY,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    path TEXT NOT NULL UNIQUE,
    format TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0, mtime REAL, sha256 TEXT,
    pages INTEGER NOT NULL DEFAULT 0,
    managed INTEGER NOT NULL DEFAULT 0,
    page_order TEXT,
    added_at REAL NOT NULL
);
CREATE INDEX ix_files_work ON files(work_id);
CREATE INDEX ix_files_sha ON files(sha256);

CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, norm TEXT NOT NULL UNIQUE);
CREATE TABLE work_people (
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    role TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (work_id, person_id, role)
);
CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL, norm TEXT NOT NULL UNIQUE);
CREATE TABLE work_tags (
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (work_id, tag_id)
);

-- Agrupaciones: series, sagas, arcos y colecciones personales. Se pueden anidar y una obra puede estar en
-- varias. Son sólo metadatos: no mueven archivos.
CREATE TABLE groups (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('series', 'saga', 'arc', 'collection')),
    name TEXT NOT NULL, norm TEXT NOT NULL,
    description TEXT, cover TEXT, cover_custom INTEGER NOT NULL DEFAULT 0,
    parent_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    extra TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL, updated_at REAL NOT NULL,
    UNIQUE (kind, norm)
);
CREATE TABLE group_works (
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    position REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (group_id, work_id)
);
CREATE INDEX ix_gw_work ON group_works(work_id);

-- Lectura
CREATE TABLE progress (
    work_id INTEGER PRIMARY KEY REFERENCES works(id) ON DELETE CASCADE,
    file_id INTEGER REFERENCES files(id) ON DELETE SET NULL,
    locator TEXT NOT NULL DEFAULT '{}', fraction REAL NOT NULL DEFAULT 0, updated_at REAL NOT NULL
);
CREATE TABLE bookmarks (
    id INTEGER PRIMARY KEY,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    locator TEXT NOT NULL, label TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE reading_log (
    id INTEGER PRIMARY KEY,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    started_at REAL NOT NULL, seconds REAL NOT NULL, from_fraction REAL, to_fraction REAL
);

-- Decisiones del usuario sobre posibles duplicados («no son duplicados»)
CREATE TABLE duplicate_ignored (a INTEGER NOT NULL, b INTEGER NOT NULL, PRIMARY KEY (a, b));

-- Fuentes, descargas y tareas
CREATE TABLE sources (
    id TEXT PRIMARY KEY, name TEXT, origin TEXT, enabled INTEGER NOT NULL DEFAULT 1,
    config TEXT NOT NULL DEFAULT '{}', status TEXT, last_error TEXT, checked_at REAL
);
CREATE TABLE user_sources (id TEXT PRIMARY KEY, kind TEXT NOT NULL, definition TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE downloads (
    id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, work_key TEXT NOT NULL, title TEXT NOT NULL,
    format TEXT NOT NULL, meta TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued', error TEXT, bytes INTEGER NOT NULL DEFAULT 0, total INTEGER,
    work_id INTEGER REFERENCES works(id) ON DELETE SET NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE tasks (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL,
    message TEXT, started_at REAL NOT NULL, finished_at REAL
);
-- Conversiones (de un archivo a otro formato) y exportaciones (lotes hacia una carpeta)
CREATE TABLE outputs (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('conversion', 'export', 'optimize')),
    title TEXT NOT NULL, format TEXT NOT NULL, path TEXT NOT NULL,
    source_bytes INTEGER, bytes INTEGER, work_ids TEXT NOT NULL DEFAULT '[]', notes TEXT, created_at REAL NOT NULL
);
CREATE TABLE profiles (name TEXT PRIMARY KEY, params TEXT NOT NULL);
"""

V2 = """
-- Páginas, catálogos y comunidades encontrados por la aplicación. No se consultan hasta que el usuario los valida.
CREATE TABLE discovered (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL UNIQUE, name TEXT NOT NULL, kind TEXT NOT NULL,
    method TEXT NOT NULL, origin TEXT NOT NULL, note TEXT,
    spec TEXT, languages TEXT NOT NULL DEFAULT '[]',
    state TEXT NOT NULL DEFAULT 'new' CHECK (state IN ('new', 'active', 'external', 'rejected')),
    result TEXT, source_id TEXT, found_at REAL NOT NULL, checked_at REAL
);
"""

MIGRATIONS: list[str] = [V1, V2]


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._all: list[sqlite3.Connection] = []
        self._lock = threading.RLock()
        self._check_version()
        self._migrate()

    def _check_version(self) -> None:
        """Una base de datos de una versión posterior se rechaza sin escribir nada en ella."""
        if not self.path.is_file():
            return
        c = sqlite3.connect(self.path)
        try:
            v = c.execute("PRAGMA user_version").fetchone()[0]
        finally:
            c.close()
        if v > len(MIGRATIONS):
            raise RuntimeError(f"La biblioteca fue creada con una versión más reciente (esquema {v}). "
                               "Actualiza la aplicación para abrirla.")

    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, check_same_thread=False, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys = ON")
            c.execute("PRAGMA journal_mode = WAL")
            c.execute("PRAGMA synchronous = NORMAL")
            self._local.conn = c
            with self._lock:
                self._all.append(c)
        return c

    @contextmanager
    def tx(self):
        """Transacción (reentrante en el mismo hilo). Las escrituras de distintos hilos se serializan."""
        with self._lock:
            c = self.conn
            if c.in_transaction:
                yield c
                return
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")

    def execute(self, sql: str, args=()) -> sqlite3.Cursor:
        with self.tx() as c:
            return c.execute(sql, args)

    def query(self, sql: str, args=()) -> list[sqlite3.Row]:
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql: str, args=()) -> sqlite3.Row | None:
        return self.conn.execute(sql, args).fetchone()

    def scalar(self, sql: str, args=()):
        r = self.conn.execute(sql, args).fetchone()
        return r[0] if r else None

    def _migrate(self) -> None:
        current = self.scalar("PRAGMA user_version")
        if current == len(MIGRATIONS):
            return
        if current > 0:
            backup = self.path.with_name(f"{self.path.name}.v{current}.bak")
            with sqlite3.connect(backup) as dst:
                self.conn.backup(dst)
            dst.close()
            log.info("Copia previa a la migración: %s", backup)
        for i in range(current, len(MIGRATIONS)):
            # executescript cierra la transacción abierta: el BEGIN/COMMIT va dentro del propio guion
            script = f"BEGIN;\n{MIGRATIONS[i]}\nPRAGMA user_version = {i + 1};\nCOMMIT;"
            try:
                self.conn.executescript(script)
            except Exception:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                raise
            log.info("Base de datos migrada a la versión %d", i + 1)

    def close(self) -> None:
        with self._lock:
            for c in self._all:
                try:
                    c.close()
                except sqlite3.Error:
                    pass
            self._all.clear()
            self._local = threading.local()
