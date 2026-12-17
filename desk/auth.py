import hashlib
import hmac
import re
import secrets
import sqlite3
import time

from fastapi import HTTPException, Request

from .db import digest, uid


def clean(s):
    s = " ".join(s.split())
    if not 1 <= len(s) <= 90:
        raise HTTPException(422, "Use a name of 1 to 90 characters.")
    return s


def email(s):
    s = s.strip().lower()
    if len(s) > 200 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", s):
        raise HTTPException(422, "Enter a valid email address.")
    return s


def password(s, salt=None):
    if not 10 <= len(s) <= 256:
        raise HTTPException(422, "Use a password between 10 and 256 characters.")
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + ":"
        + hashlib.scrypt(
            s.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=2, maxmem=64 * 1024**2
        ).hex()
    )


def verify(value, encoded):
    return hmac.compare_digest(password(value, encoded.split(":")[0]), encoded)


def new_user(c, firm, name, address, hashed, role, clients=()):
    user = uid()
    try:
        c.execute(
            "INSERT INTO users VALUES(?,?,?,?,?,?)",
            (user, firm, email(address), clean(name), hashed, role),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "That email is already registered. Sign in instead.") from None
    assign(c, firm, user, role, clients)
    return user


def assign(c, firm, user, role, clients):
    if role == "client" and len(clients) != 1:
        raise HTTPException(422, "Select exactly one workspace for a client user.")
    if role in ("owner", "admin") and clients:
        raise HTTPException(422, "Admins already have access to all clients.")
    if not set(clients) <= set(r[0] for r in c.execute("SELECT id FROM clients WHERE firm=?", (firm,))):
        raise HTTPException(404, "Workspace unavailable.")
    c.execute("DELETE FROM assignments WHERE user=? AND firm=?", (user, firm))
    c.executemany("INSERT INTO assignments VALUES(?,?,?)", ((firm, user, cid) for cid in set(clients)))


def token(request):
    return digest(request.cookies.get("desk_session", "").encode())


def who(c, request: Request, admin=False):
    user = c.execute(
        """SELECT u.id,u.name,u.email,u.firm,u.role,f.name practice FROM users u
        JOIN sessions s ON s.user=u.id JOIN firms f ON f.id=u.firm
        WHERE s.token_hash=? AND s.expires>?""",
        (token(request), time.time()),
    ).fetchone()
    if not user:
        raise HTTPException(401, "Please sign in.")
    if admin and user["role"] not in ("admin", "owner"):
        raise HTTPException(403, "Practice administrator access required.")
    return dict(user)


def workspaces(c, user):
    return [
        dict(r)
        for r in c.execute(
            """SELECT id,firm,name,revision FROM clients
        WHERE firm=? AND (? IN ('owner','admin') OR id IN (
            SELECT client FROM assignments WHERE user=? AND firm=?)) ORDER BY name""",
            (user["firm"], user["role"], user["id"], user["firm"]),
        )
    ]


def access(c, request, cid):
    user = who(c, request)
    client = next((r for r in workspaces(c, user) if r["id"] == cid), None)
    if not client:
        raise HTTPException(404, "Workspace unavailable.")
    return user, client


def document(c, cid, doc, ready=False):
    row = c.execute(
        "SELECT id,name,mime,status,attempts FROM documents WHERE client=? AND id=?", (cid, doc)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Document unavailable.")
    if ready and row["status"] != "ready":
        raise HTTPException(409, "Document is not ready.")
    return row
