# Practice Desk architecture

## Running system

One web process serves the React build, checks permissions, reads SQLite and supervises short-lived worker processes. All data remains on one persistent volume. Neither OCR nor answer generation requires a hosted model. An upload returns after original bytes and the queue record have committed together.

```mermaid
flowchart LR
  browser["Browser • session cookie"] --> api["Same-origin FastAPI"]
  api --> gate["Authenticate user → firm → assigned client"]
  subgraph tenant["One firm"]
    subgraph client["One client workspace"]
      originals[("Original bytes + SHA-256")]
      jobs[("Document status + attempt")]
      checkpoint[("Extraction JSON + page previews")]
      index[("Ready passages + facts + revision")]
      history[("Chat by user")]
    end
    other["Other clients require separate access checks"]
  end
  gate -->|upload transaction| originals
  gate -->|enqueue| jobs
  jobs --> fair["Oldest eligible firm • one active job per firm"]
  fair --> process["Bounded child process"]
  originals --> process
  process --> text["PDF text + page geometry"]
  process --> ocr["Raster fallback • local ONNX OCR"]
  text --> parse["Fields, tables, warnings, anchors"]
  ocr --> parse
  parse --> checkpoint
  checkpoint --> build["Form clause and row passages"]
  build -->|atomic publication| index
  build -->|mark Ready| jobs
  gate -->|question + optional document| cache["Revision-keyed result cache"]
  cache -->|miss| rank["Rank within authorized scope"]
  index --> rank
  rank --> answer["Extractive answer + page citations"]
  cache -->|hit| answer
  answer --> history
  answer --> browser
  gate -->|inspect or cite| checkpoint
  gate -->|download| originals
```

The boxes inside the workspace are logical partitions. SQLite has no row-level security. The server authorizes access on every request and joins each document through its client. A different firm has a separate firm root and cannot obtain a valid assignment through a cross-firm foreign key. All search evidence comes from documents in one authorized client. The user selects a workspace explicitly. Switching it remounts the chat and reloads that user's history.

## Capacity model for a larger deployment

These are planning assumptions, not benchmark measurements.

| Input | Assumption | Consequence |
| --- | --- | --- |
| Demand | 2,000 firms, 10,000 registered accountants, 2,000 concurrent users during filing week | Use stateless API replicas behind a TLS gateway. Avoid one polling timer per inactive browser tab at scale. |
| Ingestion | 80,000 documents over 10 hours, 5 pages per document, 4× peak | About 2.2 documents/s average and 8.9/s peak, roughly 45 pages/s peak. |
| OCR | 30% raster pages, 8 seconds per page per two-thread worker slot, target 70% utilization | Roughly 13.3 raster pages/s at peak. Sustaining that peak needs about 153 concurrent slots, or 306 vCPUs before overhead. A 40-slot baseline handles average demand, with burst capacity or a longer queue during spikes. Re-measure on target hardware. |
| Digital pages | 0.15 CPU-second/page estimated, 31 pages/s peak | Start with 7 vCPUs at 70% utilization for digital processing plus independent indexing capacity. |
| Queries | One question per active user per 90 seconds, 4× burst | About 22 queries/s average, 89/s burst. At 500 ms per uncached request plan for 45 concurrent requests before headroom. Load-test the actual corpus and replica count. |
| Storage | 1.5 MB original plus 0.75 MB previews, text and metadata per document | About 180 GB/day or 5.4 TB per 30 days before backups, replicas and search overhead. Apply firm-specific retention and deletion policies. |

## Production split

1. Put originals and previews in private encrypted object storage, partitioned by opaque firm, client and document IDs. Use short-lived URLs minted after authorization or stream through an access gateway. Keep relational metadata, membership, audit records, checkpoints and index versions in PostgreSQL. Add row-level policies and test them with non-owner roles. Use a transactional outbox to publish jobs. Verify uploaded objects before finalizing a job.
2. Scale text parsing, rasterization, OCR and indexing separately. Split large documents into idempotent page tasks. Limit active work per tenant by both page count and estimated pixel cost. Start with two concurrent OCR pages per firm, a per-firm token bucket and deficit round-robin scheduling across tenants. Lend spare capacity while queues are empty. Reserve a fast lane for text so an OCR backlog cannot stop it. Keep one document unpublished until all intended pages are accounted for.
3. Use leased claims with heartbeats and fencing tokens. Expired claims can be reissued, with exponential backoff and jitter for temporary dependency failures. Quarantine permanent errors and attempts beyond the budget. Keep page results content-addressed within the client. For a distributed index, build immutable generations and flip a ready pointer only after confirming all shards. Readers pin one generation. Invalidate cache keys with the new generation. Never fall back to evidence from a different workspace.
4. Replace linear passage scans with a tenant-filtered inverted index, initially PostgreSQL full-text indexes, then dedicated search replicas if latency warrants. Use exact identifier fields and phrase queries for invoice numbers. Add embeddings only if measured paraphrase recall justifies re-embedding, storage and inference costs. A distributed cache must include the permission scope, revision, filter and model version. Keep authorization outside it.
5. Before accepting private material, add verified email ownership, MFA, per-account and IP throttling, abuse controls, malware scanning, restricted no-network document sandboxes, CPU, RAM and disk quotas, audited access, encryption and restore drills. Test every tenant-level operation against two unrelated firm accounts. Separate test data from production.

## Operating signals and failures

| Signal | Starting threshold | Response |
| --- | --- | --- |
| Oldest queued job, pages waiting, arrival and completion rates, p95 ready time by stage | Queue age over 120 seconds for five minutes or arrivals above completions for ten minutes | Autoscale the saturated stage, inspect tenant fairness and display delayed status. |
| OCR timeout and error rate, low confidence fraction, worker memory | Timeout/error rate above 5% for five minutes | Open a circuit breaker for the failing dependency, queue within limits and surface failures. Continue processing text and serving ready evidence. |
| p50/p95/p99 search latency, scanned passages, database lock time, cache hit ratio | p95 above 800 ms for ten minutes | Profile query plans, limit expensive candidates, add replicas. Return a temporary service error on timeout instead of claiming the evidence was absent. |
| Ready generation compared with index generation, authorization errors, cache scope anomalies | Any inconsistent generation or cross-scope result | Fail closed, invalidate affected entries, investigate and rebuild before republishing. |
| Storage growth, free volume and backup age | Below 20% free space or a missed backup | Alert, expand storage and pause new uploads before exhausting capacity. |

Collect counts, latency histograms and opaque trace IDs. Keep file contents, names, credential material and question text out of telemetry. Expose readiness separately from liveness in production. The prototype exposes database health and per-document state. The distributed services, alerts and capacity figures above describe a scale-out plan.
