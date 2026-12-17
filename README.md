# Practice Desk

Practice Desk gives an accounting practice a private document library and evidence-backed chat for each client. Upload multiple PDFs or scans, review the recognized rows and totals, and open the highlighted page behind an answer. The app runs locally on CPU with no API key.

[Architecture and capacity](HLD/README.md) · [API, schema and job sequence](LLD/README.md) · [Evaluation and limitations](EVALUATION.md) · [Requirement checklist](REQUIREMENTS.md)

## Start here

Use Python 3.12 and Node.js 24. Run from the project root. On Windows use a normal CPython installation or the Python launcher. If the `py` launcher is missing, use `python -m venv .venv` with Python 3.12 on PATH. A Python bundled with office software may lack pip or venv.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm.cmd ci
npm.cmd run build
.\start.ps1
```

If the environment and production web build already exist, just run `.\start.ps1`. If scripts are disabled, use the direct command below.

```powershell
.\.venv\Scripts\python.exe -m uvicorn desk.api:app --host 127.0.0.1 --port 8173 --no-access-log
```

### Linux or macOS

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
npm ci
npm run build
python -m uvicorn desk.api:app --host 127.0.0.1 --port 8173 --no-access-log
```

Open [Practice Desk](http://127.0.0.1:8173). Create a practice, add a client and choose **Upload files**. The server serves the production build. Rebuild after changes to the TypeScript or CSS. Restart the server after Python changes. Run exactly one Uvicorn process for each database.

## Use the synthetic demonstration

The source archive excludes the invitation, assignment, binary fixtures, user data and credentials. The sample importer and corpus test read the separately supplied numbered folders. With the original directory tree beside this README, the importer discovers them automatically. Otherwise set `DESK_FIXTURES` to the directory containing the four numbered folders.

For a **new** database run the optional importer once. It queues 15 files and creates random passwords in the private, ignored file `data/demo-logins.txt`. Start the app to process the jobs. A pre-seeded workspace already has that file. Keep these temporary passwords private.

```powershell
# Only set this if the folders are elsewhere.
$env:DESK_FIXTURES = 'C:\path\to\UBI_SDE_Dense_Demo_Fixtures'
.\.venv\Scripts\python.exe -m desk.seed
```

On Linux or macOS use `export DESK_FIXTURES=/path/to/UBI_SDE_Dense_Demo_Fixtures` followed by `python -m desk.seed` in the activated environment. These are local demo accounts. No password is embedded in the web bundle or source.

| Practice | Role | Access |
| --- | --- | --- |
| Alder & Co. | Owner | Juniper Transit, Meridian Venue Works and Cedar Fulfilment |
| Alder & Co. | Accountant | Juniper and Meridian |
| Alder & Co. | Client | Juniper only |
| Pine Ledger | Owner | Juniper Transit, Pine Studio and OCR and recovery (damaged PDF) |

The fourth fixture folder contains samples with two different bill-to names. The importer splits those documents by client within Pine Ledger. Its Juniper workspace and Alder’s Juniper have independent IDs, memberships, histories and indexes. The two timber page images are separate test inputs, not two more complete bills.

### Five-minute review

1. Sign in as the Alder owner. In Juniper, open the steel bill and select a line item. Then open the timber invoice and choose **Review**. The displayed total remains unchanged. Select the mismatch or an ink warning to locate its source. Download the structured result with **Export JSON**.
2. Open **Ask Desk** and ask “Who supplied our steel stock, timber and safety shoes?” Follow with “What GSTIN is listed for the timber supplier?” Repeat the same question to see **Reused search**.
3. In a separate browser profile, sign in as the Alder accountant. Select Meridian and ask “Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?” Open the invoice and registration citations separately. Select only the distributor invoice and ask again. The manufacturer identifier is unavailable under that filter.
4. In Cedar, ask “What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?” Open the first citation. Then ask “What is the penalty for delayed shipments?” The latter should be unanswered.
5. Sign in as the Pine owner in a third profile. Inspect the damaged file under **OCR and recovery**. Create a fresh workspace and upload the steel invoice from folder 01. Once ready, submit the timber scan from the same folder and the damaged PDF from folder 04 together. Submit the same scan again. Ask “Who supplied steel?” both there and in Alder’s Juniper during OCR. Ask “Who supplied timber?” before and after readiness. Expect a single new timber result. The bad file fails independently. Retry is bounded, so a damaged PDF needs corrected bytes. For successful recovery after partial work run `python -m pytest -q -k failure_checkpoint`.
6. For a denied link check, open a Cedar citation as the owner and copy the **Open source page** link. Request that same URL as the Alder accountant and the Pine owner. Both receive 404. See the automated tests for all routes.

### Team access

Use **Practice team** to invite an admin, accountant or client. Select the permitted clients and share the generated single-use link privately. A client must have one workspace. The recipient enters the invited email, a name and a password. Use **Assign** to replace an existing non-admin member's assignments. Each email belongs to one firm. Creating a practice with an identical display name confers no membership.

## Limits and operations

- Each workspace has capacity for 50 active PDFs plus 50 active images. Queued, processing and ready files count. Failed jobs do not. Supported extensions are PDF, PNG, JPG and JPEG. Limit 15 MiB per file, 60 pages per PDF and 180 characters per filename. PDF page dimensions must be between 10 and 14,400 points, and text layers at most 40,000 characters per page. Images are limited to 20 megapixels and 12,000 pixels per side. Split very dense files if the extraction exceeds 12 million JSON characters.
- Batches are independent uploads. Check the job's stage and error if processing fails. Only the practice team may retry. Three attempts total include the original attempt. Upload corrected bytes for permanently invalid input.
- Files, previews, extractions, sessions, assignments, jobs, index and messages persist in `data/practice.sqlite3`. Keep the directory private. For a simple backup, stop the app and copy the whole data directory, including any SQLite sidecars, to encrypted storage. Restore while stopped. The cache is intentionally ephemeral.
- Stop the app before running `python -m desk.reindex` to recompute facts and passages from existing extractions after a search change. This increments client revisions. It does not rerun OCR.
- Native startup reads process environment variables. [Example configuration](.env.example) documents their defaults. Compose also reads a local `.env` if present. The app never requires an external OCR or model key.

## Tests

With the Python environment activated, run these from the root. On Windows substitute `.\.venv\Scripts\python.exe` for `python` if needed.

```sh
python -m pytest -q
python -m pytest -q -m "not corpus"
python -m ruff check desk tests
npm run build
```

The first command uses the supplied corpus if available. Without it the two corpus checks skip. The second runs the self-contained checks, including a generated PDF with a scanned stamp embedded on a selectable page. The rollback test injects an exception inside the indexing transaction without adding a failure switch to the public API.

Browser checks need installed Google Chrome and the original synthetic fixtures. Run `node tests/onboarding.mjs` after a web build. It starts an isolated local server on port 8079, creates a new practice and checks the invitation, upload, duplicate, export and recovery flows. With the seeded app already running on port 8173 and ready, `npm run test:ui` checks the seeded sessions, citation navigation and mobile width. Then `node tests/isolation.mjs` checks separate browser sessions, single-document filtering, cache reuse, client switching and authorization on a copied citation. Both seeded checks append questions to local sample histories. Screenshots are written under ignored `tmp/`.

## Deployment files

```sh
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

Compose binds to loopback port 8173 and uses a named data volume. Stop the native server first to free that port. The image builds the frontend in Node, installs the CPU OCR runtime, verifies model initialization and runs under a non-root user. The container starts with an empty practice database and supports self-service signup.

For a container host, build the included Dockerfile, attach one persistent writable volume at `/var/lib/desk` owned by UID 10001, and run a single replica. Inside the container the HTTP port defaults to 8000 and honors `PORT`. Check `/api/health`. Terminate TLS at the host, set `DESK_SECURE_COOKIE=1`, bound request sizes and concurrency, and disable URL logging of upload names. Start with two virtual CPUs, 4 GB RAM and one OCR worker, then measure before increasing concurrency. Do not store real client records on the demo. See the production hardening plan in HLD.

### Verify a disposable container

Run the following from the project root with the Python environment activated, Docker running and the sample folders available. The check creates an account with a random email address in a separate container with no host data mounted. Stop it after the check to remove its disposable storage.

```sh
docker build -t practice-desk:audit .
docker run --rm -d --name practice-desk-audit-test -p 127.0.0.1:8087:8000 practice-desk:audit
# Once /api/health returns ok on port 8087
python tests/container_check.py
docker stop practice-desk-audit-test
```

## Implementation and tools

The frontend uses React, TypeScript, Vite, Lucide and a locally bundled Inter font. FastAPI, Uvicorn and SQLite serve the API, assets and durable jobs. pdfplumber supplies text geometry, PDFium renders pages, and Pillow, NumPy and OpenCV handle images. RapidOCR runs bundled ONNX models locally. WordNinja can insert word boundaries in OCR output. The retrieval and reconciliation logic is deterministic Python. No external document, chat, tax or registry service receives uploaded content.

Development used OpenAI Codex for implementation and test assistance, the supplied fictional fixtures, pytest with FastAPI TestClient, Playwright with Chrome, Docker Desktop, Ruff and Prettier. The project uses no hosted inference service at runtime. Review its rules, outputs and known limitations in [the evaluation](EVALUATION.md).
