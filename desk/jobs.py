"""A durable queue with short atomic claims. One coordinator per database."""

import json
import os
import subprocess
import sys
import threading
import time

from . import db, search


def claim():
    with db.connect(True) as c:
        job = c.execute(
            """
            SELECT d.id,d.attempts,cl.firm FROM documents d JOIN clients cl ON cl.id=d.client
            JOIN firms f ON f.id=cl.firm WHERE status='queued' AND attempts<?
            AND NOT EXISTS (
             SELECT 1 FROM documents b JOIN clients bc ON bc.id=b.client
             WHERE bc.firm=cl.firm AND b.status='processing')
            ORDER BY f.last_job,d.created LIMIT 1""",
            (db.MAX_ATTEMPTS,),
        ).fetchone()
        if not job:
            return
        c.execute("UPDATE firms SET last_job=? WHERE id=?", (time.time(), job["firm"]))
        c.execute(
            "UPDATE documents SET status='processing',attempts=attempts+1,error=NULL WHERE id=?",
            (job["id"],),
        )
        return job["id"], job["attempts"] + 1


def fail(doc, attempt, message):
    with db.connect(True) as c:
        c.execute(
            """UPDATE documents SET status='failed',error=?
                    WHERE id=? AND attempts=? AND status='processing'""",
            (message, doc, attempt),
        )


def recover():
    with db.connect(True) as c:
        c.execute(
            """UPDATE documents SET status=CASE WHEN attempts<? THEN 'queued' ELSE 'failed' END,
            error='Worker interrupted. Check attempt limit.' WHERE status='processing'""",
            (db.MAX_ATTEMPTS,),
        )


def execute(doc, attempt, simulate_failure=False):
    from .extract import parse
    from .pages import Unreadable, transcribe

    try:
        with db.connect() as c:
            row = c.execute(
                """SELECT d.client,d.mime,d.extraction,o.data FROM documents d
                JOIN originals o ON o.doc=d.id WHERE d.id=? AND status='processing' AND attempts=?""",
                (doc, attempt),
            ).fetchone()
        if not row:
            return
        if row["extraction"]:
            result = json.loads(row["extraction"])
        else:
            pages, previews = transcribe(row["data"], row["mime"])
            result = parse(doc, pages)
            encoded = json.dumps(result, ensure_ascii=False)
            if len(encoded) > 12_000_000:
                raise Unreadable(
                    "Extracted text exceeds capacity. Split the document into smaller files."
                )
            with db.connect(True) as c:
                updated = c.execute(
                    """UPDATE documents SET extraction=?,stage='indexing',kind=?,pages=?,warnings=?
                    WHERE id=? AND status='processing' AND attempts=?""",
                    (encoded, result["kind"], len(pages), len(result["warnings"]), doc, attempt),
                )
                if not updated.rowcount:
                    return
                c.executemany(
                    "INSERT OR REPLACE INTO previews VALUES(?,?,?)",
                    ((doc, n, img) for n, img in enumerate(previews, 1)),
                )
        passages = [(doc, i, *p) for i, p in enumerate(search.passages(result))]
        facts = json.dumps(search.facts(result))
        with db.connect(True) as c:
            updated = c.execute(
                """UPDATE documents SET status='ready',stage='complete',facts=?
                WHERE id=? AND status='processing' AND attempts=?""",
                (facts, doc, attempt),
            )
            if not updated.rowcount:
                return
            c.execute("DELETE FROM passages WHERE doc=?", (doc,))
            c.executemany("INSERT INTO passages VALUES(?,?,?,?,?,?,?,?)", passages)
            if simulate_failure:
                raise RuntimeError("Injected indexing transaction failure")
            c.execute("UPDATE clients SET revision=revision+1 WHERE id=?", (row["client"],))
    except Unreadable as exc:
        fail(doc, attempt, str(exc))
    except Exception as exc:
        fail(doc, attempt, f"Processing failed ({type(exc).__name__}). Retry or check the original.")


def loop(stop):
    while not stop.is_set():
        job = None
        try:
            job = claim()
            if not job:
                stop.wait(0.65)
                continue
            doc, attempt = job
            timeout = max(1, int(os.getenv("DESK_TIMEOUT", "300")))
            process = subprocess.Popen(
                [sys.executable, "-m", "desk.jobs", doc, str(attempt)],
                cwd=db.ROOT,
                env={**os.environ, "DESK_DATA": str(db.folder())},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                if stop.wait(0.25) or time.monotonic() >= deadline:
                    process.kill()
                    process.wait()
                    if not stop.is_set():
                        fail(doc, attempt, "Processing timed out. Retry or split the document.")
                    break
            if process.returncode and not stop.is_set():
                fail(doc, attempt, "Worker exited unexpectedly. Retry this job.")
        except Exception:
            if job:
                fail(*job, "Worker unavailable. Retry this job.")
            stop.wait(2)


def start():
    recover()
    stop = threading.Event()
    workers = [
        threading.Thread(target=loop, args=(stop,), daemon=True)
        for _ in range(min(4, max(1, int(os.getenv("DESK_WORKERS", "2")))))
    ]
    for thread in workers:
        thread.start()
    return stop, workers


if __name__ == "__main__":
    execute(sys.argv[1], int(sys.argv[2]))
