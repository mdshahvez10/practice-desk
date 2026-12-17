"""Rebuild local search passages from committed extractions with the app stopped."""

import json

from . import db, search


def rebuild():
    db.init()
    with db.connect(True) as c:
        for row in c.execute("SELECT id,extraction FROM documents WHERE status='ready'").fetchall():
            result = json.loads(row["extraction"])
            c.execute("DELETE FROM passages WHERE doc=?", (row["id"],))
            c.executemany(
                "INSERT INTO passages VALUES(?,?,?,?,?,?,?,?)",
                ((row["id"], i, *p) for i, p in enumerate(search.passages(result))),
            )
            c.execute(
                "UPDATE documents SET facts=? WHERE id=?", (json.dumps(search.facts(result)), row["id"])
            )
        c.execute("UPDATE clients SET revision=revision+1")


if __name__ == "__main__":
    rebuild()
