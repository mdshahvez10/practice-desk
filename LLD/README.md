# Data, API and processing

## Access model

Each email has one user and one firm. A new signup without an invitation creates a fresh firm even when another firm has the same display name. A valid 48-hour, email-bound invitation is redeemed in the same transaction that creates the member. The opaque invitation code travels in a URL fragment and the signup POST body. The administrator shares the link privately. There is no mail provider or email verification.

Passwords use scrypt with a per-user random 16-byte salt, N = 32,768, r = 8, p = 2. The server compares the result in constant time. A random 36-byte session secret goes into an HttpOnly SameSite=Lax cookie with a 24-hour lifetime. The database stores only its SHA-256 digest. Sign-out deletes the session. Set `DESK_SECURE_COOKIE=1` behind HTTPS.

| Operation | Owner or admin | Accountant | Client |
| --- | --- | --- | --- |
| Manage team, issue invites, create clients | Own firm | Denied | Denied |
| List jobs, upload, ask questions, open ready sources | All firm clients | Assigned clients | One assigned client |
| Inspect extraction, export JSON, retry failed jobs | All firm clients | Assigned clients | Denied |
| Read chat history | Own messages in an accessible workspace | Same | Same |

`auth.who` derives the current actor from a live session. `auth.access` intersects the requested client ID with authorized workspaces from the actor's firm. `auth.document` requires both document ID and client ID. There is no public original or preview path. Every citation goes back through the same checks. Changing assignments takes effect on the next request, including cache hits. Chat rechecks access before saving. Filtering a question by a foreign document ID fails even inside an otherwise accessible workspace. The browser refreshes membership on focus and authorization failures. It scopes the active screen to the signed-in user and selected client, and restores the original document filter when repeating a historical question.

## Storage

[Executable DDL](../desk/schema.sql) is the source of truth. SQLite runs with WAL and foreign keys. Identifiers are random 128-bit hex strings, except sequential message IDs and one-based page numbers.

```mermaid
erDiagram
  FIRMS ||--o{ USERS : employs
  FIRMS ||--o{ CLIENTS : manages
  FIRMS ||--o{ INVITATIONS : issues
  USERS ||--o{ SESSIONS : authenticates
  USERS ||--o{ ASSIGNMENTS : receives
  CLIENTS ||--o{ ASSIGNMENTS : permits
  USERS ||--o{ MESSAGES : asks
  CLIENTS ||--o{ MESSAGES : scopes
  CLIENTS ||--o{ DOCUMENTS : contains
  DOCUMENTS ||--|| ORIGINALS : stores
  DOCUMENTS ||--o{ PREVIEWS : renders
  DOCUMENTS ||--o{ PASSAGES : indexes
```

- Composite foreign keys on assignments and messages bind both the user and client to the same firm. Owners and admins have implicit access.
- Documents contain original file metadata, stage, status, attempts, safe failure detail, extraction JSON and compact searchable facts. The original bytes live separately to keep listing and ranking reads small.
- Each preview has a unique document and page. Passage keys are document and sequence. Rows store a page, normalized box, heading, short passage text, nearby lines and normalized terms.
- Clients own the index revision. Messages record the revision, question, filter, citations and response as seen at the time. History is user-specific. Each question is independent, with no hidden reuse of conversational context.

## HTTP contract

The API and web build share one origin. Send the session cookie, JSON bodies unless noted, and `X-Desk: 1` on every mutation. The server rejects browser requests marked cross-site for writes. No CORS permissions are granted. The application disables interactive API docs and returns its schema at `GET /openapi.json`. File upload and binary responses are detailed below.

| Method and path | Input | Result |
| --- | --- | --- |
| GET /api/health | None | Database check, `{"ok":true}` |
| POST /api/signup | name, email, password, practice or invitation | 201, establishes a session. Password length 10–256. |
| POST /api/login | email, password | 200, establishes a session |
| POST /api/logout | Empty object | Invalidates current cookie |
| GET /api/me | None | id, name, email, practice, firm, role and clients with id, firm, name, revision |
| POST /api/clients | name | 201, new client ID |
| GET /api/team | None | Array of members and assigned client IDs |
| POST /api/invites | email, role, clients array of IDs | 201, single-use invitation code. Roles admin, accountant or client. Reissuing supersedes a previous code in that firm. |
| PUT /api/team/{user} | clients array | Replace assignments atomically. A client user needs exactly one. |
| GET /api/clients/{client}/documents | None | revision and documents array with ID, name, size, MIME, created Unix seconds, status, stage, attempts, kind, pages, warnings count and error |
| POST /api/clients/{client}/documents?name={filename} | URL-encoded name, raw file bytes as application/octet-stream | 202, `{"id":"…","status":"queued","duplicate":false}`. A duplicate returns the existing ID and its current state. |
| POST /api/clients/{client}/documents/{doc}/retry | Empty object | 202, same ID queued again |
| GET /api/clients/{client}/documents/{doc}/original | None | Original bytes as an attachment |
| GET /api/clients/{client}/documents/{doc}/pages/{page} | One-based page | JPEG preview of the ready page used for highlighting |
| GET /api/clients/{client}/documents/{doc}/extraction | Optional `download=true` | JSON. The flag adds attachment disposition. |
| POST /api/clients/{client}/chat | question up to 600 characters and optional document_id or null | answer, citations, question, document_id, revision and cache status |
| GET /api/clients/{client}/chat | None | At most 50 most recent messages for this user and client, oldest first |

Errors use a `detail` string. Common responses include 401 for missing login, 403 for a forbidden action, 404 for inaccessible resources, 409 for an invalid transition, 413 for oversize requests and 422 for invalid fields or unsupported file types. A damaged PDF with an accepted name enters the queue and fails extraction.

## Upload to evidence

```mermaid
sequenceDiagram
  participant U as Client browser
  participant A as Authorized API
  participant D as SQLite WAL
  participant W as Worker supervisor
  participant P as Isolated job process
  U->>A: POST bytes + filename
  A->>A: Check session, firm, client and size
  A->>D: BEGIN IMMEDIATE, dedup + capacity, insert job and original
  D-->>A: COMMIT or existing job ID
  A-->>U: 202 + stable ID
  W->>D: Claim eligible queued job and increment attempt
  W->>P: Start bounded job
  par Existing evidence
    U->>A: Ask while work runs
    A->>D: Read authorized ready snapshot
    A-->>U: Answer and page citations
  and Background processing
    P->>D: Read original or extraction checkpoint
    P->>P: Render, extract, validate, reconcile
    P->>D: Commit previews and structured output, stage indexing
    P->>P: Prepare indexed facts and passages
    P->>D: Replace passages, mark ready, increment revision atomically
  end
  U->>A: Repeat question
  A->>D: Authorize, read new revision and ready passages
  A-->>U: Fresh response including new evidence
  U->>A: Open citation
  A->>D: Recheck client and document, fetch page
  A-->>U: Preview with normalized highlight coordinates
```

The browser submits each selected file independently and continues after a rejected item. Server admission uses SHA-256 and UNIQUE(client, sha). Same name with new bytes is a new document. There is no cross-client fingerprint lookup. Each client may have up to 50 active PDFs and 50 active images. The check counts queued, processing and ready jobs of that type under the upload write lock. Failed jobs retain their metadata and original bytes without taking a slot. A retry checks capacity under the same lock.

```mermaid
stateDiagram-v2
  [*] --> Queued
  Queued --> Extracting: atomic claim
  Queued --> Indexing: claim with checkpoint
  Extracting --> Indexing: checkpoint committed
  Indexing --> Ready: atomic publish
  Extracting --> Failed: unreadable, error or timeout
  Indexing --> Failed: rollback or timeout
  Failed --> Queued: manual retry below attempt limit
  Extracting --> Queued: restart with budget
  Indexing --> Queued: restart with budget
  Ready --> [*]
```

Extracting and indexing use status `processing` with distinct stages. Failure retains that stage. The third failed attempt is terminal, including interrupted work at restart. A stale worker must match the current attempt and processing status before it can commit. Killing a worker cannot publish a partial index. The supervisor checks every 250 ms while processing. The default timeout is 300 seconds for a complete document. Each child has its own native OCR and PDF runtime. One coordinator runs per database, with two worker slots by default, capped at four and at one active job per firm. Claims prefer the least recently served eligible firm and then the oldest queued document. There is no unbounded automatic retry.

## Extraction representation

All anchors use the same shape. The bounding box is [left, top, right, bottom] in [0, 1], relative to the displayed, orientation-corrected page with top-left origin. Multiply by preview width and height. Uploaded bytes are retained unchanged. Text anchors remain useful if a viewer renders pages at another resolution.

```json
{
  "value": "11890.00",
  "source": {
    "document_id": "example-document-id",
    "page": 1,
    "box": [0.08, 0.61, 0.71, 0.64],
    "anchor": "Amount due: INR 11,890.00"
  }
}
```

The coordinates above are illustrative. The actual export contains the following properties.

| Key | Meaning |
| --- | --- |
| document_id, kind | Stable ID and inferred document class |
| pages | One-based number, method (text, ocr, mixed), transcription and lines with text, box, confidence and optional ink flag |
| fields | Identified names mapped to the value and source pair above. Missing fields are omitted. Roles include vendor, vendor_gstin, buyer, buyer_gstin, manufacturer, registrant and registration_gstin. |
| items | Description, quantity, unit, unit_price, amount, row source and header source. Unknown cells use null. Decimal strings preserve zero and negative signs. |
| tables, register | Tables store header cells and ordered rows with sources. Register entries also map printed column names to cells, one record per tax line. |
| annotations, warnings | Anchored ink readings and review issues. Warnings have code, message and source. |
| adjustments, reconciliation | Signed printed adjustments, row sum, expected amount including adjustments, printed minus expected difference and anchor. Values remain null if comparison is unavailable. |

The renderer preserves cell boundaries with vertical bars. Digital pages group text by geometric baseline and whitespace. A page without digital lines uses full-page OCR. With digital lines present, raster insets covering at least 1.5% of the page trigger selective OCR. More than six qualifying insets or one larger than 80% switches to a single full-page region. Blank or tiny crops are skipped. Mixed pages preserve digital lines and map non-overlapping OCR coordinates back into the page before sorting. Full scans use OpenCV to estimate orientation from long rules. Inset crops keep page orientation. RapidOCR recognizes spans, and WordNinja suggests spaces in joined English words. A separate color mask marks possible handwritten regions and retries up to three unresolved wide blue regions per OCR pass. Lines under 0.91 confidence are marked for inspection, and very low scores are replaced with an uncertainty marker. Ink lines and readings under 0.65 confidence are excluded from ordinary passage ranking. A specific request for annotations can return an unverified reading with a page link. OCR runs in the job process and any exception or timeout fails the affected job. A column mapper uses header labels and horizontal alignment before a numeric fallback. Parallel buyer, vendor and manufacturer labels maintain independent GSTIN associations. Decimal calculations compare printed subtotals and totals, without changing them.

## Retrieval and reuse

Invoice questions first bind product terms to row sources, then obtain role-specific fields from those documents. A separate registration needs a matching normalized legal name for manufacturer attribution. If the invoice identifies both parties as the same legal name, the answer can cite the matching seller identifier. A credit note can cite an original bill using its printed reference and matching vendor. The register counter groups extracted lines by section and page. It never deduplicates by invoice number.

For prose, index short passages of up to six adjacent lines with clause and heading context. The ranker uses workspace-local inverse document frequency, term overlap, heading bonuses, length normalization and domain-specific time-period and amendment signals. Time-period matches use the sentence containing the duration and its heading to avoid borrowing the subject of a nearby sentence. A deadline result can include the specific rule, the general rule it overrides and a notice that refers to the agreement. A weak match or missing requested concept yields a no-answer response. A second part of one message asking for “their GSTIN” can reuse a single party role and subject from the first part. A standalone pronoun cannot pull information from earlier chat messages. This deterministic path uses no generative model. Supporting evidence includes section, exact passage, neighboring text, filename, page and box. Different periods and explicit amendments can be surfaced together. The reader can inspect both sources before deciding which applies. Numeric markers map to the one-based positions of the citations array. Bracketed numbers in uploaded text cannot create application links.

The in-process LRU caches the assembled answer and citations, including negative answers. Its key contains firm, client, committed revision, document filter, retrieval version (`extractive-v4`) and lowercased whitespace-normalized question. It holds 128 entries for up to 300 seconds each. The server still checks authorization and writes each user's history separately. Repeating a question returns `cache=hit`, shown as **Reused search**. The first query under a new key returns `miss`, shown as **Fresh search**. Publication and the revision bump commit together. A query concurrent with publication sees a consistent older snapshot. The next query bypasses the old key. Model, tokenization or ranking changes require a version change and a passage rebuild when the index format changes. A restart empties the cache.
