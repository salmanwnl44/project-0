# Implementation and delivery plan

The first release takes an approved local email export through scanning, extraction, storage, evidence retrieval, claim verification, and audit export. It must handle unseen inputs and questions through the same path. Mailbox integration and a UI can be planned after the first release. The assessment brief and approved fixtures are available to authorized team members outside this public repository.

## Critical path

1. **M0 · Environment and rubric.** Inventory scanner, OCR models, Python, containers, PostgreSQL, disk, memory and optional accelerator. Record versions and run a clean install. Convert the private brief into a local requirement-to-test matrix. Distribute independent review assignments before the pilot.
2. **M1 · Intake.** Store immutable email bytes, parse MIME and quoted chronology, quarantine the requested attachment, and produce complete scan receipts. Gate extraction on the verdict and matching source digest. Prove clean and held paths on synthetic fixtures.
3. **M2 · Vertical slice.** Render a difficult page, OCR it, reconstruct structured evidence, persist chunks, retrieve them after restart, and export a cited answer. Confirm original-page geometry and signed decimal handling.
4. **M3 · Full-document extraction.** Start the resumable batch once the pilot passes. Record page census, render and OCR versions, completion, outstanding regions, and retries. Independently enumerate required readable evidence and contextual relationships while the batch runs.
5. **M4 · Structure and index.** Implement table headers, continuations, charts, hierarchy and notes. Commit evidence, chunk links, and embeddings by revision. Reconcile expected, stored and searchable IDs before publishing an active revision.
6. **M5 · Answers.** Add question decomposition, hybrid retrieval, typed claims, evidence checks, calculation service, abstentions, and audit exports. Run the full assessment question set and compare against the independent key.
7. **M6 · Acceptance and package.** Exercise failure recovery and unseen input and questions. Run from a clean checkout with documented configuration. Archive manifests, scoring and timings in approved storage.

## Same-day execution budget

Use elapsed time from kickoff. Move downstream dates if the pilot disproves the capacity assumption.

| Time | Work | Exit evidence |
|---|---|---|
| 0:00–0:25 | M0 and first intake controls | Requirements matrix, tool smoke results, scan receipt or hold |
| 0:25–1:00 | M1/M2 vertical slice | Cited answer from one difficult page and timed representative OCR sample |
| 1:00–3:00 | M3/M4 batch and indexing, independent reference work | Accounted-for pages, index census, reference availability |
| 3:00–4:15 | M5 and regression passes | Claim-level evaluation for the assessment set |
| 4:15–5:15 | M6 recovery, reproducibility and unseen demo | Clean run, failure receipts, unseen-query results |
| 5:15–5:50 | Final packaging and review | Versioned handoff and verdict for each release gate |

At the pilot checkpoint, divide remaining representative work by measured effective throughput and include retry and index time. Benchmark denser pages separately if their timing dominates. Preserve completed artifacts if the batch needs tuning. Freeze optional features at the recovery checkpoint. If full acceptance slips, retain a runnable build and report missing evidence and the gate it blocks.

## Ownership

| Role | Accountable for |
|---|---|
| Build owner | Critical path, dependency decisions, and packaged run |
| Extraction owner | Page census, evidence structure, and retry queue |
| AI and retrieval owner | Evidence candidate quality, claim verifier, abstention cases |
| Independent reviewer | Reference preparation, discrepancy adjudication, and approval |
| Release owner | Gate results, reproducibility, and public repository data review |

One person can cover multiple implementation roles. An independent reviewer must prepare or approve references separately from system generation.

## Release gates

- **A01:** Original bytes and decoded attachment agree with the manifests, scanning completed successfully, and physical page coverage reconciles.
- **A02:** Required readable units, fields, table and visual relations, and chunk coverage independently match the reference.
- **A03:** Durable storage and index membership reconcile by revision, with no unexpected IDs, duplicates, or orphaned links.
- **A04:** Required answers and claim citations independently match the reference. Calculations recompute, and evidence gaps yield explicit abstentions.
- **A05:** Failure and restart scenarios behave as designed. A clean environment reproduces the expected run and unseen-input demo.

Record each gate as pass, fail, or unproven with the measured counts, supporting receipt, and owner. Full acceptance requires all gates to pass.
