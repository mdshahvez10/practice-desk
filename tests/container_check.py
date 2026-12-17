"""End-to-end check for an isolated disposable container on loopback port 8087."""

import os
import secrets
import time
from pathlib import Path

import httpx


def check():
    root = Path(os.environ.get("DESK_FIXTURES", next(Path.cwd().glob("UBI*Candidate/UBI*"), "missing")))
    if not root.is_dir():
        raise SystemExit("Set DESK_FIXTURES to the folder containing the numbered sample folders.")
    with httpx.Client(
        base_url="http://127.0.0.1:8087", headers={"X-Desk": "1"}, trust_env=False, timeout=30
    ) as browser:
        assert browser.get("/api/health").raise_for_status().json() == {"ok": True}
        assert "Practice Desk" in browser.get("/").raise_for_status().text
        user = dict(
            name="Review",
            practice="Container review",
            email=secrets.token_hex(10) + "@example.org",
            password=secrets.token_urlsafe(20),
        )
        assert browser.post("/api/signup", json=user).status_code == 201

        def new_client(name):
            result = browser.post("/api/clients", json=dict(name=name)).raise_for_status().json()
            return "/api/clients/" + result["id"]

        def submit(workspace, pattern):
            path = next(root.glob(pattern))
            res = browser.post(
                workspace + "/documents", params={"name": path.name}, content=path.read_bytes()
            )
            assert res.status_code == 202
            return res.json()

        def wait_for(workspace, identifier, state="ready"):
            until = time.monotonic() + 320
            while time.monotonic() < until:
                docs = browser.get(workspace + "/documents").raise_for_status().json()["documents"]
                job = next(doc for doc in docs if doc["id"] == identifier)
                if job["status"] == state:
                    return job
                assert job["status"] in {"queued", "processing"}, (
                    job["status"],
                    job["stage"],
                    job["error"],
                )
                time.sleep(0.5)
            raise TimeoutError("Processing did not finish within 320 seconds")

        def ask(workspace, question):
            return (
                browser.post(workspace + "/chat", json=dict(question=question)).raise_for_status().json()
            )

        x, y = new_client("Juniper Transit"), new_client("Cedar Fulfilment")
        steel = submit(x, "01_*/01*.pdf")
        wait_for(x, steel["id"])
        assert "Northforge" in ask(x, "Who supplied our steel?")["answer"]
        timber = submit(x, "01_*/02*.pdf")
        again = submit(x, "01_*/02*.pdf")
        assert again["duplicate"] and again["id"] == timber["id"]
        agreement = submit(y, "03_*/02*.pdf")
        bad = submit(y, "04_*/corrupted*.pdf")
        wait_for(x, timber["id"])
        assert "05DEMOX0205T1ZX" in ask(x, "What GSTIN is listed for the timber supplier?")["answer"]
        extraction = (
            browser.get(x + "/documents/" + timber["id"] + "/extraction").raise_for_status().json()
        )
        assert len(extraction["items"]) == 24 and extraction["reconciliation"]["difference"] == "75.00"
        wait_for(y, agreement["id"])
        q = "What is the claim deadline for a delayed temperature-controlled shipment?"
        reply = ask(y, q)
        assert "14 calendar days" in reply["answer"] and reply["citations"][0]["page"] == 13
        assert ask(y, q)["cache"] == "hit"
        assert browser.get(y + "/documents/" + agreement["id"] + "/pages/13").status_code == 200
        assert browser.get(x + "/documents/" + agreement["id"] + "/pages/13").status_code == 404
        assert wait_for(y, bad["id"], "failed")["stage"] == "extraction"
        print(
            "PASS: frontend, signup, text and OCR, totals, duplicate, failure, query reuse and citation scope"
        )


if __name__ == "__main__":
    check()
