"""Short-lived SQLite connections. All tenant data is rooted in clients."""

import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 15 * 1024 * 1024
MAX_PAGES = 60
MAX_ATTEMPTS = 3
MAX_PER_TYPE = 50
MIMES = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}


def uid():
    return secrets.token_hex(16)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def folder():
    return Path(os.environ.get("DESK_DATA", ROOT / "data")).resolve()


@contextmanager
def connect(write=False):
    c = sqlite3.connect(folder() / "practice.sqlite3", timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def init():
    folder().mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.commit()
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript((ROOT / "desk" / "schema.sql").read_text())


def full(c, client, mime):
    # PDFs have their own quota. A scan must never displace a PDF slot.
    return (
        c.execute(
            """SELECT count(*) FROM documents WHERE client=? AND status!='failed'
           AND (mime='application/pdf')=?""",
            (client, mime == "application/pdf"),
        ).fetchone()[0]
        >= MAX_PER_TYPE
    )


def enqueue(c, client, name, data):
    name = name.replace("\\", "/").split("/")[-1].strip()
    ext = name.rsplit(".", 1)[-1].lower()
    if len(name) > 180 or any(ord(ch) < 32 for ch in name):
        raise ValueError("Invalid filename or longer than 180 characters.")
    if "." not in name or ext not in MIMES:
        raise ValueError("Choose a PDF, PNG or JPEG file.")
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Empty file or larger than 15 MiB.")
    key = digest(data)
    existing = c.execute(
        "SELECT id,status FROM documents WHERE client=? AND sha=?", (client, key)
    ).fetchone()
    if existing:
        return {**existing, "duplicate": True}
    if full(c, client, MIMES[ext]):
        family = "PDFs" if ext == "pdf" else "images"
        raise ValueError(f"This workspace already has {MAX_PER_TYPE} active {family}.")
    doc = uid()
    c.execute(
        "INSERT INTO documents(id,client,name,mime,size,sha,created) VALUES(?,?,?,?,?,?,?)",
        (doc, client, name, MIMES[ext], len(data), key, time.time()),
    )
    c.execute("INSERT INTO originals VALUES(?,?)", (doc, data))
    return {"id": doc, "status": "queued", "duplicate": False}
