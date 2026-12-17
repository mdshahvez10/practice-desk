"""Use independent session cookies, a new database and the real worker functions."""

import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from desk import db, jobs, search
from desk.api import app
from desk.extract import parse


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("DESK_DATA", str(tmp_path))
    monkeypatch.setenv("DESK_SECURE_COOKIE", "0")
    db.init()


def signup(name="A", invitation=""):
    # Do not start lifespan threads. Each test explicitly controls dequeue/commit order.
    session = TestClient(app, headers={"x-desk": "1"})
    res = session.post(
        "/api/signup",
        json=dict(
            name=name,
            email=name + "@example.org",
            password=secrets.token_urlsafe(16),
            practice="Demo",
            invitation=invitation,
        ),
    )
    assert res.status_code == 201
    return session


def client(s, name="Workspace"):
    return "/api/clients/" + s.post("/api/clients", json={"name": name}).json()["id"]


def upload(s, url, data, name="invoice.pdf"):
    res = s.post(url + "/documents", params={"name": name}, content=data)
    assert res.status_code == 202, res.text
    return res.json()


def listing(s, url):
    return s.get(url + "/documents").json()["documents"]


def ask(s, url, question, doc=None):
    res = s.post(url + "/chat", json={"question": question, "document_id": doc})
    assert res.status_code == 200, res.text
    return res.json()


def simple(vendor="Bay Supplies", product="Pencils"):
    """A tiny independent PDF layout with text in one stream, no sample files needed."""
    lines = [
        "Invoice #A13",
        "Vendor: " + vendor,
        "Date: 2026-09-12",
        "Currency: USD",
        "Description Qty Unit price Amount",
        product + " 2 1.50 3.00",
        "Credit 0 0.50 0.00",
        "Total: 3.00",
    ]
    return text_pdf(lines)


def text_pdf(lines, raster=None):
    stream = "BT /F1 12 Tf 40 740 Td 22 TL " + " ".join(f"({s}) Tj T*" for s in lines) + " ET"
    resources = "/Font<</F1 4 0 R>>"
    if raster is not None:
        resources += "/XObject<</Stamp 6 0 R>>"
        stream += " q 300 0 0 50 40 520 cm /Stamp Do Q"
    objects = [
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1>>",
        f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<<{resources}>>/Contents 5 0 R>>",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        f"<</Length {len(stream)}>>\nstream\n{stream}\nendstream",
    ]
    if raster is not None:
        blob = raster.tobytes().hex() + ">"
        objects.append(
            f"<</Type/XObject/Subtype/Image/Width {raster.width}/Height {raster.height}"
            f"/ColorSpace/DeviceGray/BitsPerComponent 8/Filter/ASCIIHexDecode/Length {len(blob)}>>\nstream\n{blob}\nendstream"
        )
    size = len(objects) + 1
    out = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n"
    start = len(out)
    out += f"xref\n0 {size}\n0000000000 65535 f \n" + "".join(f"{n:010} 00000 n \n" for n in offsets)
    return (out + f"trailer\n<</Size {size}/Root 1 0 R>>\nstartxref\n{start}\n%%EOF\n").encode()


def test_real_ocr_inset_on_selectable_page():
    """The raster stamp is only 3% of the page, below a full-page scan threshold."""
    from PIL import Image, ImageDraw, ImageFont

    from desk.pages import transcribe

    stamp = Image.new("L", (600, 100), 255)
    ImageDraw.Draw(stamp).text(
        (20, 18), "Approved shipment", font=ImageFont.load_default(size=54), fill=0
    )
    pages, _ = transcribe(text_pdf(["Dispatch memo", "River depot"], stamp), "application/pdf")
    page = pages[0]
    assert page["method"] == "mixed"
    assert page["text"].startswith("Dispatch memo\nRiver depot")
    line = next(row for row in page["lines"] if "approved" in row["text"].lower())
    x, y, r, b = line["box"]
    assert 0.06 <= x < r <= 0.56 and 0.27 <= y < b <= 0.35


def test_dedup_state_and_validation():
    a = signup()
    x = client(a)
    data = simple()
    doc = upload(a, x, data)
    assert doc["status"] == "queued"
    assert upload(a, x, data, "renamed.pdf") == dict(doc, duplicate=True)
    assert upload(a, x, simple("Cove"), "invoice.pdf")["id"] != doc["id"]
    y = client(a, "Second")
    assert upload(a, y, data)["id"] != doc["id"]
    job = jobs.claim()
    assert listing(a, x)[-1]["status"] == "processing"
    assert jobs.claim() is None
    assert a.get(x + "/documents/" + doc["id"] + "/extraction").status_code == 409
    jobs.execute(*job)
    assert listing(a, x)[-1]["status"] == "ready"
    result = a.get(x + "/documents/" + doc["id"] + "/extraction").json()
    assert result["items"][1]["quantity"] == "0"
    assert result["items"][1]["unit"] is None
    assert result["fields"]["total"]["value"] == "3.00"
    assert result["reconciliation"]["difference"] == "0.00"
    assert a.post(x + "/documents?name=x.xlsx", content=data).status_code == 422
    assert a.post(x + "/documents?name=empty.pdf", content=b"").status_code == 422
    assert a.post(x + "/documents?name=huge.pdf", content=b"x" * (db.MAX_BYTES + 1)).status_code == 413


def test_access_and_revocation():
    a, b = signup(), signup("B")
    x, y = client(a), client(a, "Other")
    cid = x.split("/")[-1]
    doc = upload(a, x, simple())["id"]
    jobs.execute(*jobs.claim())
    path = x + "/documents/" + doc
    invite = a.post(
        "/api/invites",
        json=dict(email="staff@example.org", role="accountant", clients=[y.split("/")[-1]]),
    ).json()
    staff = signup("staff", invite["invitation"])
    assert [c["name"] for c in staff.get("/api/me").json()["clients"]] == ["Other"]
    assert staff.post("/api/clients", json={"name": "Extra"}).status_code == 403
    assert (
        b.post(
            "/api/invites", json=dict(email="u@example.org", role="client", clients=[cid])
        ).status_code
        == 404
    )
    assert (
        b.post(
            "/api/signup",
            json=dict(
                email="staff@example.org",
                password="invalid-test-only",
                name="X",
                invitation=invite["invitation"],
            ),
        ).status_code
        == 403
    )
    for session in staff, b:
        for target in [
            x + "/documents",
            x + "/chat",
            path + "/extraction",
            path + "/extraction?download=true",
            path + "/pages/1",
            path + "/original",
        ]:
            assert session.get(target).status_code == 404
        assert session.post(x + "/chat", json={"question": "Hello"}).status_code == 404
        assert session.post(path + "/retry").status_code == 404
        assert session.post(x + "/documents?name=x.pdf", content=simple()).status_code == 404
    assert staff.get(y + "/documents/" + doc + "/pages/1").status_code == 404
    assert staff.post(y + "/chat", json={"question": "Hello", "document_id": doc}).status_code == 404
    member = "/api/team/" + staff.get("/api/me").json()["id"]
    assert a.put(member, json={"clients": [cid]}).status_code == 200
    assert staff.get(path + "/pages/1").status_code == 200
    assert a.put(member, json={"clients": []}).status_code == 200
    assert staff.get(path + "/original").status_code == 404
    code = a.post(
        "/api/invites", json=dict(email="client@example.org", role="client", clients=[cid])
    ).json()
    guest = signup("client", code["invitation"])
    assert guest.get(path + "/extraction").status_code == 403
    assert guest.get(path + "/pages/1").status_code == 200
    assert guest.get(y + "/documents").status_code == 404
    assert "Bay Supplies" in ask(guest, x, "Who supplied pencils?")["answer"]
    assert a.get(x + "/chat").json() == []
    guest.post("/api/logout")
    assert guest.get(path + "/original").status_code == 401


def test_admin_and_single_workspace_client():
    owner, other = signup(), signup("Outside")
    first = client(owner)
    foreign = client(other)
    invitation = owner.post(
        "/api/invites", json=dict(email="admin@example.org", role="admin", clients=[])
    ).json()["invitation"]
    wrong = dict(
        name="Someone",
        email="wrong@example.org",
        password=secrets.token_urlsafe(16),
        invitation=invitation,
    )
    assert other.post("/api/signup", json=wrong).status_code == 403
    admin = signup("admin", invitation)
    second = client(admin, "Second")
    assert admin.get(first + "/documents").status_code == 200
    assert admin.get(foreign + "/documents").status_code == 404
    one, two, three = [url.split("/")[-1] for url in (first, second, foreign)]
    invite = dict(email="customer@example.org", role="client", clients=[one, two])
    assert admin.post("/api/invites", json=invite).status_code == 422
    invite["clients"] = [one]
    guest = signup("customer", admin.post("/api/invites", json=invite).json()["invitation"])
    member = "/api/team/" + guest.get("/api/me").json()["id"]
    assert admin.put(member, json={"clients": [three]}).status_code == 404
    assert admin.put(member, json={"clients": []}).status_code == 422
    assert other.put(member, json={"clients": [three]}).status_code == 404
    upload(guest, first, simple())
    jobs.execute(*jobs.claim())
    assert "Bay Supplies" in ask(guest, first, "Who supplied pencils?")["answer"]
    assert admin.put(member, json={"clients": [two]}).status_code == 200
    assert guest.get(first + "/chat").status_code == 404
    assert guest.post(first + "/chat", json={"question": "Who supplied pencils?"}).status_code == 404
    assert guest.post(first + "/documents?name=x.pdf", content=simple()).status_code == 404
    assert guest.get(second + "/chat").json() == []
    assert ask(guest, second, "Who supplied pencils?")["answer"] == search.NO_ANSWER
    assert guest.get("/api/team").status_code == 403


def test_failure_checkpoint_retry_and_restart():
    a = signup()
    x = client(a)
    broken = upload(a, x, b"corrupted")["id"]
    doc = upload(a, x, simple())["id"]
    jobs.execute(*jobs.claim())
    assert listing(a, x)[-1]["stage"] == "extraction"
    assert listing(a, x)[-1]["status"] == "failed"
    jobs.execute(*jobs.claim(), simulate_failure=True)
    assert listing(a, x)[0]["stage"] == "indexing"
    assert listing(a, x)[0]["status"] == "failed"
    assert ask(a, x, "Who supplied pencils?")["answer"] == search.NO_ANSWER
    with db.connect() as c:
        assert c.execute("SELECT count(*) FROM passages").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM previews").fetchone()[0] == 1
    assert a.post(x + "/documents/" + doc + "/retry").status_code == 202
    stale = jobs.claim()
    jobs.recover()
    live = jobs.claim()
    jobs.execute(*stale)
    assert listing(a, x)[0]["status"] == "processing"
    jobs.execute(*live)
    assert listing(a, x)[0]["status"] == "ready"
    assert "Bay Supplies" in ask(a, x, "Who supplied pencils?")["answer"]
    for _ in range(2):
        assert a.post(x + "/documents/" + broken + "/retry").status_code == 202
        jobs.execute(*jobs.claim())
    assert a.post(x + "/documents/" + broken + "/retry").status_code == 409


def test_ready_filter_cache_and_parallel_firms():
    a, b = signup(), signup("B")
    x, y = client(a), client(b)
    doc = upload(a, x, simple())["id"]
    jobs.execute(*jobs.claim())
    question = "Who supplied pens?"
    assert ask(a, x, question)["cache"] == "miss"
    assert ask(a, x, question)["cache"] == "hit"
    assert ask(a, x, question, doc)["cache"] == "miss"
    assert ask(b, y, question)["cache"] == "miss"
    upload(a, x, simple("Fern", "Pens"))
    upload(b, y, simple("Lake", "Pens"))
    ja, jb = jobs.claim(), jobs.claim()
    assert ja and jb
    assert "Bay Supplies" in ask(a, x, "Who supplied pencils?")["answer"]
    assert ask(a, x, question)["answer"] == search.NO_ANSWER
    jobs.execute(*ja)
    jobs.execute(*jb)
    fresh = ask(a, x, question)
    assert fresh["cache"] == "miss" and "Fern" in fresh["answer"] and "Lake" not in fresh["answer"]
    assert ask(a, x, question, doc)["answer"] == search.NO_ANSWER
    assert "Lake" in ask(b, y, question)["answer"]


def test_concurrent_dedup_and_capacity():
    s = signup()
    url = client(s)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: upload(s, url, simple()), range(6)))
    assert sum(not r["duplicate"] for r in results) == 1
    for i in range(49):
        upload(s, url, simple(f"Vendor {i}"))
    assert s.post(url + "/documents?name=file.pdf", content=simple("51")).status_code == 422
    assert len(listing(s, url)) == 50
    assert upload(s, url, simple())["duplicate"]


def test_missing_values_not_filled():
    text = "Invoice No. 120\nVendor: New vendor\nDescription | Amount\nWidgets | 0.00\nTotal: 0.00"
    result = parse(
        "d",
        [
            dict(
                number=1,
                text=text,
                lines=[dict(text=line, box=[0, 0, 1, 1], confidence=1) for line in text.splitlines()],
            )
        ],
    )
    assert result["items"][0]["unit_price"] is None
    assert result["items"][0]["quantity"] is None
    assert result["items"][0]["amount"] == "0.00"
    assert "currency" not in result["fields"]
    assert "date" not in result["fields"]


def test_new_layout_roles_alignment_and_missing():
    from desk.pages import group_lines

    words = []
    rows = [
        [(30, "Tax invoice No. PX-90")],
        [(30, "Invoice date: 2026-05-01"), (310, "Due date: 2026-06-01")],
        [(30, "Bill to"), (310, "Seller")],
        [(30, "Paper Store"), (310, "Pine Engineering")],
        [(30, "GSTIN: TEST-BUYER-105"), (310, "GSTIN: TEST-SELLER-109")],
        [(30, "Item description"), (280, "Qty"), (370, "Unit rate"), (490, "Line total")],
        [(30, "Batch 2026"), (280, "2"), (490, "50.00")],
        [(30, "Trial run"), (280, "0"), (370, "14.00"), (490, "0.00")],
        [(30, "Grand total"), (490, "EUR 50.00")],
    ]
    for i, row in enumerate(rows):
        for x, text in row:
            words.append(([x, 25 * i, x + len(text) * 5, 25 * i + 12], text, 1))
    lines = group_lines(words, 600, 800)
    result = parse(
        "other", [dict(number=1, lines=lines, text="\n".join(line["text"] for line in lines))]
    )
    fields = {k: v["value"] for k, v in result["fields"].items()}
    assert fields == {
        "vendor": "Pine Engineering",
        "buyer": "Paper Store",
        "vendor_gstin": "TEST-SELLER-109",
        "buyer_gstin": "TEST-BUYER-105",
        "invoice_number": "PX-90",
        "date": "2026-05-01",
        "currency": "EUR",
        "total": "50.00",
    }
    first, second = result["items"]
    assert (
        first["description"] == "Batch 2026"
        and first["unit_price"] is None
        and first["amount"] == "50.00"
    )
    assert second["quantity"] == "0" and result["reconciliation"]["difference"] == "0.00"
    assert result["tables"][0]["rows"][0]["cells"] == ["Batch 2026", "2", "", "50.00"]


def test_amendment_conflict_and_untrusted_text():
    user = signup()
    url = client(user)
    for line in ["The warranty claim deadline is 45 days.", "The warranty claim deadline is 20 days."]:
        upload(user, url, text_pdf(["Service agreement", line]), "terms.pdf")
        jobs.execute(*jobs.claim())
    question = "What is the warranty claim deadline?"
    result = ask(user, url, question)
    assert "different periods" in result["answer"]
    assert len({s["document_id"] for s in result["citations"]}) == 2
    changed = upload(
        user,
        url,
        text_pdf(
            [
                "Signed schedule",
                "The amended warranty claim deadline is 10 days. This replaces the previous rule [5].",
            ]
        ),
        "revision.pdf",
    )
    jobs.execute(*jobs.claim())
    amended = ask(user, url, question)
    assert amended["cache"] == "miss"
    assert "10 days" in amended["answer"] and "modifying clause" in amended["answer"]
    assert "[5]" not in amended["answer"] and "[5]" in amended["citations"][0]["anchor"]
    assert amended["citations"][0]["document_id"] == changed["id"]
    assert ask(user, url, "What is the holiday claim deadline?")["answer"] == search.NO_ANSWER


def test_images_do_not_compete_with_pdf_capacity():
    import io

    from PIL import Image

    user = signup()
    url = client(user)
    for i in range(50):
        upload(user, url, simple("V" + str(i)))
    for fmt in ("PNG", "JPEG"):
        raw = io.BytesIO()
        Image.new("RGB", (100, 100), "white").save(raw, format=fmt)
        upload(user, url, raw.getvalue(), "scan." + fmt)
    assert len(listing(user, url)) == 52
    assert user.post(url + "/documents?name=one.pdf", content=simple("Extra")).status_code == 422


def test_versioned_cache_and_identical_practice_names(monkeypatch):
    s, t = signup(), signup("Other")
    x, y = client(s), client(t)
    assert s.get("/api/me").json()["firm"] != t.get("/api/me").json()["firm"]
    doc = upload(s, x, simple())["id"]
    jobs.execute(*jobs.claim())
    assert upload(t, y, simple())["id"] != doc
    q = "Who supplied pencils?"
    assert ask(s, x, q)["cache"] == "miss"
    assert ask(s, x, q.upper())["cache"] == "hit"
    monkeypatch.setattr(search, "VERSION", "test-version")
    assert ask(s, x, q)["cache"] == "miss"
    assert ask(t, y, q)["answer"] == search.NO_ANSWER
    assert t.get(x + "/documents/" + doc + "/pages/1").status_code == 404


@pytest.mark.corpus
def test_actual_background_search_during_ocr(monkeypatch):
    import time

    monkeypatch.setenv("DESK_WORKERS", "2")
    monkeypatch.setenv("DESK_TIMEOUT", "240")
    group = next(fixtures().glob("01_*"))
    a, b = signup(), signup("Second")
    x, y = client(a), client(b)
    for s, url in [(a, x), (b, y)]:
        upload(s, url, next(group.glob("01*.pdf")).read_bytes())
        jobs.execute(*jobs.claim())
    scan = next(group.glob("02*.pdf")).read_bytes()
    with TestClient(app):
        first = upload(a, x, scan, "scan.pdf")
        assert first["status"] == "queued"
        duplicate = upload(a, x, scan, "again.pdf")
        assert duplicate["duplicate"] and duplicate["id"] == first["id"]

        def wait_for(state, seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                job = listing(a, x)[0]
                if job["status"] == state:
                    return
                assert job["status"] != "failed", job
                time.sleep(0.15)
            pytest.fail("Did not reach " + state)

        wait_for("processing", 15)
        for s, url in [(b, y), (a, x)]:
            assert "Northforge" in ask(s, url, "Who supplied steel?")["answer"]
        q = "Who supplied timber?"
        assert ask(a, x, q)["answer"] == search.NO_ANSWER
        assert listing(a, x)[0]["status"] == "processing"
        wait_for("ready", 245)
        answer = ask(a, x, q)
        assert answer["cache"] == "miss" and answer["answer"].count("Cedarline") == 1
        assert len(listing(a, x)) == 2
        assert ask(b, y, q)["answer"] == search.NO_ANSWER
        assert ask(a, x, q)["cache"] == "hit"


def fixtures():
    root = Path(os.environ.get("DESK_FIXTURES", next(db.ROOT.glob("UBI*Candidate/UBI*"), "missing")))
    if not root.is_dir():
        pytest.skip("Set DESK_FIXTURES to run the full sample corpus.")
    return root


@pytest.mark.corpus
def test_real_corpus_and_evidence():
    owner = signup()
    x, y, z, w = [client(owner, name) for name in "XYZW"]
    data = {}
    locations = {}
    for i, url in enumerate((x, y, z, w), 1):
        for path in sorted(next(fixtures().glob(f"{i:02d}_*")).iterdir()):
            if path.suffix.lower()[1:] not in db.MIMES:
                continue
            d = upload(owner, url, path.read_bytes(), path.name)["id"]
            jobs.execute(*jobs.claim())
            if "corrupted" in path.name:
                assert listing(owner, url)[0]["status"] == "failed"
                continue
            key = i, path.name[:2] if not path.name.startswith("timber") else path.suffix
            locations[key] = d
            data[key] = res = owner.get(url + "/documents/" + d + "/extraction").json()
            assert res["document_id"] == d
            for f in [*res["fields"].values(), *res["items"], *res["warnings"], *res["register"]]:
                src = f["source"]
                assert src["document_id"] == d and 1 <= src["page"] <= len(res["pages"])
                assert all(0 <= p <= 1 for p in src["box"])
    assert len(data) == 14
    assert len(data[1, "01"]["items"]) == 30
    assert data[1, "01"]["fields"]["total"]["value"] == "112406.80"
    assert data[1, "01"]["reconciliation"]["difference"] == "0.00"
    timber = data[1, "02"]
    assert len(timber["items"]) == 24 and timber["reconciliation"]["difference"] == "75.00"
    assert "Recheck freight" in str(timber["annotations"])
    assert len(data[2, "04"]["register"]) == 173
    assert (
        "173 extracted tax lines" in ask(owner, y, "How many tax lines are in the register?")["answer"]
    )
    assert (
        "21 extracted tax lines" in ask(owner, y, "How many credit rows are in the register?")["answer"]
    )
    assert data[2, "02"]["fields"]["original_invoice"]["value"] == "RM-071"
    assert data[2, "02"]["fields"]["total"]["value"] == "-2102.76"
    assert len(data[3, "02"]["pages"]) == 24
    assert "Cross-check logger" in str(data[3, "03"]["annotations"])
    assert data[4, "03"]["reconciliation"]["difference"] == "10.00"
    for ext in (".jpg", ".png"):
        assert len(data[4, ext]["items"]) == 16 and "Recheck" in str(data[4, ext]["annotations"])
    invite = owner.post(
        "/api/invites",
        json=dict(email="review@example.org", role="accountant", clients=[y.split("/")[-1]]),
    ).json()
    reviewer = signup("review", invite["invitation"])
    steel = "Who supplied our steel?"
    assert "Northforge" in ask(owner, x, steel)["answer"]
    assert "Rivetlane" in ask(reviewer, y, steel)["answer"]
    assert reviewer.get(x + "/documents/" + locations[1, "01"] + "/pages/1").status_code == 404
    all_three = ask(owner, x, "Who supplied our steel stock, timber and safety shoes?")["answer"]
    assert all(v in all_three for v in ("Northforge", "Cedarline", "Dockstep"))
    combined = ask(
        owner,
        x,
        "Who supplied our steel stock, timber and safety shoes? What GSTIN is listed for the timber supplier?",
    )["answer"]
    assert all(v in combined for v in ("Northforge", "Cedarline", "Dockstep", "05DEMOX0205T1ZX"))
    assert "05DEMOX0441J1ZX" not in combined and "05DEMOX0119D1ZX" not in combined
    assert "05DEMOX0205T1ZX" in ask(owner, x, "What GSTIN is listed for the timber supplier?")["answer"]
    roles = "Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?"
    answer = ask(owner, y, roles)
    assert all(v in answer["answer"] for v in ("Arcbeam Rolling Works", "Rivetlane", "05DEMOX0105A1ZX"))
    assert {i["document_id"] for i in answer["citations"]} == {locations[2, "01"], locations[2, "03"]}
    assert (
        "05DEMOX0071R1ZX" not in ask(owner, y, "What is the GSTIN for Arcbeam Rolling Works?")["answer"]
    )
    assert "Arcbeam Rolling Works" in ask(owner, y, "Who is the registrant?")["answer"]
    assert (
        "RM-071"
        in ask(owner, y, "What is the original invoice referred to by this credit note?")["answer"]
    )
    assert "not found" in ask(owner, y, roles, locations[2, "01"])["answer"].lower()
    deadline = "What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?"
    answer = ask(owner, z, deadline)
    assert "14 calendar days" in answer["answer"] and "30 calendar days" in answer["answer"]
    assert "does not change or state" in answer["answer"] and "overrides" in answer["answer"]
    assert answer["citations"][0]["page"] == 13 and "13.2" in answer["citations"][0]["section"]
    assert ask(owner, z, deadline)["cache"] == "hit"
    assert ask(owner, z, "What is the CEO's favourite food?")["answer"] == search.NO_ANSWER
    assert ask(owner, z, "What is the penalty for delayed shipments?")["answer"] == search.NO_ANSWER
    assert ask(owner, x, "Who supplied copper?")["answer"] == search.NO_ANSWER
    assert "14 calendar days" not in ask(owner, z, deadline, locations[3, "01"])["answer"]
    assert owner.get(w + "/chat").json() == []
    assert "Juniper Transit" in ask(owner, x, "Who is the bill-to party on the steel invoice?")["answer"]
    unknown = ask(owner, x, "What is the GSTIN for Lockstep Footwear Works?")
    assert "Not found" in unknown["answer"] and "05DEMOX0119D1ZX" not in unknown["answer"]
    followup = ask(owner, x, "Who is the manufacturer of safety footwear? What is their GSTIN?")
    assert "Lockstep" in followup["answer"] and "Not found" in followup["answer"]
    assert "05DEMOX" not in followup["answer"]
    assert ask(owner, x, "What is their GSTIN?")["answer"] == search.NO_ANSWER
    known = ask(owner, y, "Who manufactured the steel? What is their GSTIN?")
    assert "05DEMOX0105A1ZX" in known["answer"] and "05DEMOX0071R1ZX" not in known["answer"]
    general = ask(owner, z, "What is the claim deadline?")["answer"]
    assert (
        "30 calendar days" in general
        and "14 calendar days" in general
        and "20 business days" not in general
    )
    receipt = ask(owner, z, "When is a claim received?")
    assert [s["page"] for s in receipt["citations"]] == [20]
    dispute = ask(owner, z, "What is the invoice dispute deadline?")
    assert "20 business days" in dispute["answer"] and "14 calendar days" not in dispute["answer"]
    assert [s["page"] for s in dispute["citations"]] == [9]
    for q in ["Who is the steel supplier’s CEO?", "What is the timber supplier bank account number?"]:
        assert ask(owner, x, q)["answer"] == search.NO_ANSWER
    assert (
        "Recheck freight"
        in ask(owner, x, "What is the handwritten note on the timber invoice?")["answer"]
    )
    assert "75.00" in ask(owner, x, "Which invoice has a mismatch?")["answer"]
    assert "2 hours 45 minutes" in ask(owner, z, "How much was the delay?")["answer"]
    dual = ask(owner, y, "What GSTIN belongs to the steel supplier and the manufacturer?")["answer"]
    assert "05DEMOX0105A1ZX" in dual and "05DEMOX0071R1ZX" in dual
    credit = ask(owner, y, "What does the credit note amend?")
    assert {s["document_id"] for s in credit["citations"]} == {locations[2, "01"], locations[2, "02"]}
    assert "RM-071" in credit["answer"] and "-2102.76" in credit["answer"]
    assert (
        "30 calendar days"
        in ask(owner, z, "What is the claim deadline for a standard shipment?")["answer"]
    )
    assert (
        "14 calendar days"
        in ask(owner, z, "How long do we have to file a delayed cold-chain claim?")["answer"]
    )
    for doc in data.values():
        for t in doc["tables"]:
            for row in t["rows"]:
                assert len(row["cells"]) == len(t["header"])
                assert row["source"]["document_id"] == doc["document_id"]
        for item in doc["items"]:
            assert item["header"]["page"] <= item["source"]["page"]
            assert (
                item["amount"] is not None
                and item["unit_price"] is not None
                and item["quantity"] is not None
            )
    assert len(data[3, "03"]["tables"][-1]["rows"]) == 14
