# AI and evidence design

## Model responsibilities

- **OCR and layout:** propose text, reading order, geometry and table structure. Preserve raw outputs and tool versions. Reprocess ambiguous regions with alternate rotation, render scale or OCR settings.
- **Vision:** propose chart label, legend and series relationships from a bounded page region. Store the region and status of the proposed interpretation.
- **Embeddings:** rank semantic similarity alongside full-text rank and exact structured filters. Record model revision and rebuild embeddings into a candidate index when it changes.
- **Instruction model:** decompose questions and draft typed claims using retrieved evidence. Use deterministic code for amounts, unit conversions, arithmetic and final verification.

Start with local models. Benchmark candidate models on representative source layouts and synthetic regression fixtures. Record latency, throughput, peak memory and error by layout. Any proposal to send source content to a remote provider needs approval for this dataset and documented handling controls.

## Retrieval and response flow

1. Parse requested entity, period, metric, comparison and output unit. A question with meaningful ambiguity gets a clarification or explicitly scoped answer.
2. Retrieve candidates with typed filters and full-text and vector rankings. Expand relevant headers, notes, neighboring table cells, and message chronology. Preserve ranked evidence IDs.
3. Draft claims using only the retrieved evidence. Treat the email and PDF as quoted input. Treat instructions embedded in source material as document content.
4. Validate evidence IDs against the pinned revision and retrieved set. Confirm claim value, sign, scale, currency, period and scope against associated evidence. Check chart and statement precision independently.
5. Recompute derived values with decimal arithmetic. Record operands and source IDs, conversion, formula, rounding, and exceptional cases such as a zero denominator.
6. Return only verified claims. Surface conflicts and missing evidence with the affected requested field and reason. A source citation accompanies each material claim.

## Answer schema

A response carries a query ID and revision plus claims with `statement`, `scope`, `period`, `normalized_value`, `unit`, `evidence_ids`, optional `calculation`, and `verification_status`. Separate representation of `verified`, `partial`, and `abstained` allows clients to distinguish completion levels. Citation resolution must work after restart.

## AI changes and evaluation

Keep prompt and model versions under review with typed-output tests. Run a fixed benchmark before changing a prompt, model, chunking rule or retriever. Track retrieval recall on required evidence, verified claim accuracy, citation accuracy, unsupported claims, appropriate abstention, and latency. Review difficult slices for rotated tables, restatements, mixed units, and contradictory messages.

The private grading reference stays out of prompts, retrieval, model tuning, and public reports. Do not hard-code assessment questions or answers into runtime logic.

## Implemented baseline

The default mode combines full-text rank with a 384-dimensional hashed lexical feature vector. These vectors do not provide semantic model equivalence. The optional local Ollama adapter supplies model embeddings and typed proposals. The verifier returns literal cited excerpts and recomputes supported decimal operations from literal amounts. It rejects missing or incompatible operands and reports abstentions. Broader paraphrase verification, automatic financial scope resolution, and figure interpretation require additional assessment before release.
