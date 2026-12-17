"""Same-origin HTTP API. Every document route checks client membership before lookup."""

import json
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import auth, db, jobs, search

BASE = "/api/clients/{cid}"
DOC = BASE + "/documents/{doc}"


@asynccontextmanager
async def lifespan(app):
    db.init()
    stop, threads = jobs.start()
    yield
    stop.set()
    for thread in threads:
        thread.join(timeout=4)


app = FastAPI(title="Practice Desk", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("x-desk") != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "Use a same-origin request with X-Desk."}, 403)
        if int(request.headers.get("content-length", "0")) > db.MAX_BYTES:
            return JSONResponse({"detail": "File exceeds 15 MiB."}, 413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'self'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Check the required fields and their lengths."}, 422)


class Login(BaseModel):
    email: str
    password: str


class Signup(Login):
    name: str
    practice: str = ""
    invitation: str = ""


class Client(BaseModel):
    name: str


class Assignments(BaseModel):
    clients: list[str]


class Invitation(Assignments):
    email: str
    role: Literal["admin", "accountant", "client"]


class Query(BaseModel):
    question: str = Field(min_length=1, max_length=600)
    document_id: str | None = None


def signed_in(c, user, response):
    raw = secrets.token_urlsafe(36)
    c.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    c.execute("INSERT INTO sessions VALUES(?,?,?)", (db.digest(raw.encode()), user, time.time() + 86400))
    response.set_cookie(
        "desk_session",
        raw,
        max_age=86400,
        httponly=True,
        samesite="lax",
        secure=os.getenv("DESK_SECURE_COOKIE") == "1",
    )
    return {"ok": True}


@app.get("/api/health")
def health():
    with db.connect() as c:
        c.execute("SELECT id FROM firms LIMIT 1")
    return {"ok": True}


@app.post("/api/signup", status_code=201)
def signup(body: Signup, response: Response):
    address = auth.email(body.email)
    hashed = auth.password(body.password)
    with db.connect(True) as c:
        if body.invitation:
            invite = c.execute(
                "DELETE FROM invitations WHERE token_hash=? AND email=? AND expires>? RETURNING *",
                (db.digest(body.invitation.strip().encode()), address, time.time()),
            ).fetchone()
            if not invite:
                raise HTTPException(403, "Invitation is invalid, expired or for another email.")
            user = auth.new_user(
                c,
                invite["firm"],
                body.name,
                address,
                hashed,
                invite["role"],
                json.loads(invite["clients"]),
            )
        else:
            firm = db.uid()
            c.execute("INSERT INTO firms(id,name) VALUES(?,?)", (firm, auth.clean(body.practice)))
            user = auth.new_user(c, firm, body.name, address, hashed, "owner")
        return signed_in(c, user, response)


@app.post("/api/login")
def login(body: Login, response: Response):
    with db.connect() as c:
        row = c.execute(
            "SELECT id,password FROM users WHERE email=?", (auth.email(body.email),)
        ).fetchone()
    if not row or not auth.verify(body.password, row["password"]):
        raise HTTPException(401, "Email or password is incorrect.")
    with db.connect(True) as c:
        return signed_in(c, row["id"], response)


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with db.connect(True) as c:
        c.execute("DELETE FROM sessions WHERE token_hash=?", (auth.token(request),))
    response.delete_cookie("desk_session")
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    with db.connect() as c:
        user = auth.who(c, request)
        return {**user, "clients": auth.workspaces(c, user)}


@app.post("/api/clients", status_code=201)
def create_client(request: Request, body: Client):
    with db.connect(True) as c:
        user = auth.who(c, request, True)
        cid = db.uid()
        try:
            c.execute(
                "INSERT INTO clients(id,firm,name) VALUES(?,?,?)",
                (cid, user["firm"], auth.clean(body.name)),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "This client already exists.") from None
        return {"id": cid}


@app.get("/api/team")
def team(request: Request):
    with db.connect() as c:
        user = auth.who(c, request, True)
        return [
            {
                **r,
                "clients": [
                    x[0] for x in c.execute("SELECT client FROM assignments WHERE user=?", (r["id"],))
                ],
            }
            for r in c.execute(
                "SELECT id,name,email,role FROM users WHERE firm=? ORDER BY name", (user["firm"],)
            )
        ]


@app.put("/api/team/{user_id}")
def assign(request: Request, user_id: str, body: Assignments):
    with db.connect(True) as c:
        admin = auth.who(c, request, True)
        user = c.execute(
            "SELECT role FROM users WHERE id=? AND firm=?", (user_id, admin["firm"])
        ).fetchone()
        if not user:
            raise HTTPException(404, "Member unavailable.")
        auth.assign(c, admin["firm"], user_id, user["role"], body.clients)
        return {"ok": True}


@app.post("/api/invites", status_code=201)
def invite(request: Request, body: Invitation):
    with db.connect(True) as c:
        admin = auth.who(c, request, True)
        address = auth.email(body.email)
        if c.execute("SELECT id FROM users WHERE email=?", (address,)).fetchone():
            raise HTTPException(409, "Email already in use. Each account belongs to one practice.")
        if not set(body.clients) <= set(r["id"] for r in auth.workspaces(c, admin)):
            raise HTTPException(404, "Workspace unavailable.")
        if body.role == "client" and len(body.clients) != 1:
            raise HTTPException(422, "Choose one workspace for a client.")
        if body.role == "admin" and body.clients:
            raise HTTPException(422, "Admins can access all workspaces.")
        code = secrets.token_urlsafe(24)
        c.execute(
            "DELETE FROM invitations WHERE (firm=? AND email=?) OR expires<?",
            (admin["firm"], address, time.time()),
        )
        c.execute(
            "INSERT INTO invitations VALUES(?,?,?,?,?,?)",
            (
                db.digest(code.encode()),
                admin["firm"],
                address,
                body.role,
                json.dumps(body.clients),
                time.time() + 172800,
            ),
        )
        return {"invitation": code}


@app.get(BASE + "/documents")
def listing(request: Request, cid: str):
    with db.connect() as c:
        _, client = auth.access(c, request, cid)
        docs = c.execute(
            """SELECT id,name,mime,size,created,status,stage,attempts,error,kind,pages,warnings
                       FROM documents WHERE client=? ORDER BY created DESC""",
            (cid,),
        )
        return {"revision": client["revision"], "documents": [dict(r) for r in docs]}


def store(request, cid, name, data):
    with db.connect(True) as c:
        auth.access(c, request, cid)
        try:
            return db.enqueue(c, cid, name, data)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e


@app.post(BASE + "/documents", status_code=202)
async def upload(request: Request, cid: str, name: str):
    with db.connect() as c:
        auth.access(c, request, cid)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > db.MAX_BYTES:
            raise HTTPException(413, "File exceeds 15 MiB.")
        data.extend(chunk)
    return await run_in_threadpool(store, request, cid, name, bytes(data))


@app.post(DOC + "/retry", status_code=202)
def retry(request: Request, cid: str, doc: str):
    with db.connect(True) as c:
        user, _ = auth.access(c, request, cid)
        if user["role"] == "client":
            raise HTTPException(403, "Ask your accountant to retry this upload.")
        item = auth.document(c, cid, doc)
        if item["status"] != "failed" or item["attempts"] >= db.MAX_ATTEMPTS:
            raise HTTPException(409, "Only failed jobs with attempts remaining may be retried.")
        if db.full(c, cid, item["mime"]):
            raise HTTPException(409, "The workspace has reached its limit for this file type.")
        c.execute("UPDATE documents SET status='queued',error=NULL WHERE id=?", (doc,))
        return {"id": doc, "status": "queued"}


@app.get(DOC + "/extraction")
def extraction(request: Request, cid: str, doc: str, download: bool = False):
    with db.connect() as c:
        user, _ = auth.access(c, request, cid)
        if user["role"] == "client":
            raise HTTPException(403, "Only practice members can inspect or export structured data.")
        auth.document(c, cid, doc, True)
        data = c.execute("SELECT extraction FROM documents WHERE id=?", (doc,)).fetchone()[0]
        headers = {"Content-Disposition": f'attachment; filename="{doc}.json"'} if download else {}
        return Response(data, media_type="application/json", headers=headers)


@app.get(DOC + "/original")
def original(request: Request, cid: str, doc: str):
    with db.connect() as c:
        user, _ = auth.access(c, request, cid)
        row = auth.document(c, cid, doc, user["role"] == "client")
        data = c.execute("SELECT data FROM originals WHERE doc=?", (doc,)).fetchone()[0]
        return Response(
            data,
            media_type=row["mime"],
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''" + quote(row["name"], safe="")
            },
        )


@app.get(DOC + "/pages/{page}")
def preview(request: Request, cid: str, doc: str, page: int):
    with db.connect() as c:
        auth.access(c, request, cid)
        auth.document(c, cid, doc, True)
        image = c.execute("SELECT data FROM previews WHERE doc=? AND page=?", (doc, page)).fetchone()
        if not image:
            raise HTTPException(404, "Page unavailable.")
        return Response(image[0], media_type="image/jpeg")


@app.get(BASE + "/chat")
def history(request: Request, cid: str):
    with db.connect() as c:
        user, _ = auth.access(c, request, cid)
        rows = c.execute(
            "SELECT payload FROM messages WHERE user=? AND client=? ORDER BY id DESC LIMIT 50",
            (user["id"], cid),
        )
        return [json.loads(row[0]) for row in rows][::-1]


@app.post(BASE + "/chat")
def chat(request: Request, cid: str, body: Query):
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Ask a question.")
    with db.connect() as c:
        user, client = auth.access(c, request, cid)
        if body.document_id:
            auth.document(c, cid, body.document_id, True)
        answer = search.ask(c, client, body.document_id, question)
    payload = dict(
        **answer, question=question, document_id=body.document_id, revision=client["revision"]
    )
    with db.connect(True) as c:
        current, _ = auth.access(c, request, cid)
        if current["id"] != user["id"]:
            raise HTTPException(403, "Session changed.")
        c.execute(
            "INSERT INTO messages(firm,user,client,payload) VALUES(?,?,?,?)",
            (user["firm"], user["id"], cid, json.dumps(payload)),
        )
    return payload


@app.get("/")
def home():
    return FileResponse(db.ROOT / "dist" / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/assets", StaticFiles(directory=db.ROOT / "dist" / "assets", check_dir=False), name="assets")
