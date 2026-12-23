# System design

## Data flow

```mermaid
flowchart LR
  E[Local email] --> Q[Immutable intake and quarantine]
  Q --> S{Scan verdict}
  S -->|Clean| P[PDF census and rendering]
  S -->|Held| H[Hold receipt]
  P --> O[OCR and structure]
  O --> D[(PostgreSQL evidence and chunks)]
  D --> I[Reconcile and publish revision]
  I --> R[Retrieve evidence]
  R --> V[Draft and verify claims]
  V --> A[Answer and audit export]
```

A Python CLI is the first entry point. The CLI invokes a local ClamAV executable. The Compose and PostgreSQL integration is a planned milestone. Extraction uses PyMuPDF and a benchmarked local OCR engine. Keep the embedding, OCR, and instruction model versions explicit and replaceable through configuration. Store large immutable objects in approved local storage and reference them from PostgreSQL.

## Processing contracts

| Record | Key fields and invariants |
|---|---|
| Delivery and message | Delivery ID, byte digest, message ID, correspondent metadata, timestamp and offset, body representation, attachment links, quoted chronology and provenance. A repeated delivery records an attempt. |
| Attachment and scan attempt | Byte length, digest, MIME disposition, quarantine key, scanner and signature versions, limits, timestamps, verdict and diagnostics. Only a complete clean receipt for matching bytes grants parser eligibility. |
| Revision and page | Source ID, tool and model fingerprint, original physical page number, printed label when available, dimensions, rotation, render key, extraction status and attempt. Page IDs reconcile with the physical census. |
| Evidence unit | Canonical ID, kind, page or email source, original region, raw reading, normalized value, currency, scale, sign, row and column paths, scope, period, and parent or continuation links. |
| Chunk and index entry | Revision, chunk ID, heading path, representation, evidence links, embedding model revision and indexed status. Every required unit links to at least one chunk. |
| Query and claim | Query ID, active revision, ranked candidates, evidence IDs, assertion and result, calculation trace, verifier outcome, and abstention reason. |
| Receipt | Stage, run and attempt IDs, start/end timestamps, versions, input and output digests, counts, state, and diagnostic code. |

Coordinates use one-based physical page numbers with a top-left origin in original page space. Preserve page dimensions and the transformation applied during rendering and deskew. Store financial values as signed decimals alongside raw strings, currency and scale. Keep structured source units canonical across overlapping chunks.

## Quoted email provenance

Intake preserves the original EML and decoded body alternatives. Each delivery records one canonical thread using a nonblank plain-text body when available and a deterministic text projection when the message is HTML-only. A body alternative does not become another message. The current message uses the outer MIME headers. Recognized quoted header blocks capture sender, recipient, subject and date when present. Recognized reply attributions are kept as source text. Entries follow displayed quote order. Raw sent dates are retained, and a timestamp without an explicit offset is stored without an offset.

Header and body spans use zero-based Unicode character offsets and exclusive ends in the selected decoded body or the stored HTML text projection. The current message's headers come from the MIME envelope and have no body span for the header itself. The source digest, MIME part index and representation identify the text to slice. Treat ambiguous text as part of the enclosing body and retain the original alternatives for further analysis.

## Planned command surface

| Command | Outcome |
|---|---|
| `review ingest <email>` | Records the delivery and immutable source ID |
| `review scan <delivery-id>` | Produces clean or held receipts for quarantined attachments |
| `review process <source-id>` | Counts, renders, extracts, structures and checkpoints pages |
| `review reconcile <source-id>` | Reconciles coverage and atomically publishes a complete indexed revision |
| `review ask <source-id> "<question>"` | Returns verified claims with evidence or an explicit abstention |
| `review status <run-id>` | Reports progress, blockers and retryable work |
| `review export <run-id>` | Produces human-readable and JSON audit reports |

Commands return a nonzero status for blocked or incomplete stage outcomes. JSON should carry a stable diagnostic code, run ID and a retryability indicator. Retrieving insufficient evidence is a normal query outcome, represented in the response schema.

## Consistency and recovery

- Use unique keys for bytes and canonical unit IDs and transactions for evidence plus its links. Record delivery attempts separately from deduplicated sources.
- Acknowledge page completion after artifact checks and durable state commit. Reuse a checkpoint only when its source and stage version fingerprint match.
- Stage index entries under a candidate revision. Publish the active revision pointer in a transaction after two-way ID reconciliation. Queries pin one revision for their lifetime.
- Resume with new attempt records and preserve prior diagnostics. Reconcile orphaned staged artifacts after interrupted writes.
- Model or OCR failures are visible as incomplete evidence, and a failed stage cannot mark its revision complete.

See [Security](../SECURITY.md) for trust boundaries and [AI design](AI.md) for evidence and answer rules.

## Page review flags

OCR records preserve both original-page coordinates for citations and the orientation-corrected layout coordinates used to infer row candidates. Candidate raster table rows preserve observed headings, amount strings, normalized values, signed units, and header regions. Figure captions and footnote candidates are recorded separately. Unverified table context, visual series, and footnote relationships remain flagged for independent review.

A raster table may carry column headings from the preceding physical page when the next caption explicitly marks the same table as continued and the observed cells align with those headings. The row remains a review candidate. Its citation records the current row region and the original header page, region, and image digest. Repeated visible headers take precedence. Missing, mismatched, or ambiguous headings stay unresolved.

When assessment mode is selected, numbered prompt lines remain in the persisted email audit. Their units are classified as questions and excluded from answer retrieval and claim verification so a prompt cannot serve as its own evidence. The question spans are part of the published revision identity.

Visual analysis records candidate relationships only when labels and printed amounts occupy the same aligned row near an identified figure. Candidate evidence preserves separate label, amount, and caption bounds. These associations are available to reviewers and cannot serve as automatically verified answer claims.
