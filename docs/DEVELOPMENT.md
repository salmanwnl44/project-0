# Work environment

The bootstrap works on Python 3.12 with no third-party runtime dependencies. Compose provisions the scanner, qpdf, PyMuPDF, OCR, and PostgreSQL with pgvector. Direct CLI use requires the corresponding local tools and Python dependencies.

```powershell
$env:PYTHONPATH = 'src'
python -m review_pipeline doctor --json
python -m unittest discover -s tests -v
python -m review_pipeline ingest tests/fixtures/synthetic.eml --work-dir artifacts
```

On POSIX shells, use `export PYTHONPATH=src`. The work directory must support hard links for atomic publication of immutable files. Use a local filesystem and place this directory outside the checkout for approved source data. Doctor reports only tool and configuration presence. It does not test scanner signatures or service readiness.

## Host and bootstrap

- Use a supported Windows host with a Linux container backend, or a supported Linux host. Record OS, CPU, available RAM and disk, and optional accelerator. Check container availability before installing models.
- Use Git, Python 3.12, and Docker Compose. Pin application dependencies, image versions, and model revisions when the bootstrap is implemented. Document the lockfile refresh process and smoke-test on a clean checkout.
- Create an isolated checkout in a writable workspace. Keep authorized source files and independent references outside the checkout. Use synthetic smoke inputs for normal development.
- Provide local scanner signatures, OCR and embedding weights, a configured database, and a work directory. Run the environment smoke test against these dependencies before moving to the real fixture.
- Keep original inputs mounted read-only. Use writable locations for quarantine, scanner scratch space, derivatives, and database data. Mount scanner signatures and model caches separately from source evidence.

## Configuration contract

| Setting | Purpose |
|---|---|
| `PROJECT0_INPUT_DIR` | Approved read-only input directory |
| `PROJECT0_WORK_DIR` | Quarantine, renders, OCR output, manifests, and reports |
| `PROJECT0_DATABASE_URL` | Local development database secret |
| `PROJECT0_MODEL_DIR` | Local OCR, embedding, and inference assets |
| `PROJECT0_LOG_LEVEL` | Diagnostic verbosity with source text redacted |
| `PROJECT0_MAX_WORKERS` | Bounded parallel page processing |

Validate required settings and tool availability at startup. Keep local overrides and credentials out of version control. Print diagnostic codes and readiness status without printing secret values.

## Local scanner setup and smoke check

Use a supported ClamAV release. Place the trusted `clamscan` executable on PATH and initialize official signatures with FreshClam. Record `clamscan --version`, then run the CLI against the synthetic intake fixture. Keep signature maintenance separate from an active acceptance run.

```powershell
$env:PYTHONPATH = 'src'
$delivery = python -m review_pipeline ingest tests/fixtures/synthetic.eml --work-dir artifacts | ConvertFrom-Json
python -m review_pipeline scan $delivery.delivery_id --work-dir artifacts
```

The scanner receives a private snapshot of digest-verified quarantine bytes. The receipt records engine and signature versions, byte count, limits, verdict, and diagnostic. The configured limits are 128 MiB per file, 512 MiB expanded data, 100,000 entries, recursion depth 25, maximum signature age 7 days, and a 180-second process timeout. Detection, warnings, uncertainty, missing signatures, process failures, and changes in the observed signature revision hold the attempt. The clean-read gate verifies receipt identity and rechecks the attachment digest before returning bytes to a future PDF parser. Keep the work directory writable only to the approved worker account.

The checked-in suite substitutes scanner results. The smoke command above requires a real executable and signatures. The synthetic MIME attachment is clean test text and exercises intake and scanning only.

See [ClamAV scanning documentation](https://docs.clamav.net/manual/Usage/Scanning.html) and the [clamscan manual](https://github.com/Cisco-Talos/clamav/blob/main/docs/man/clamscan.1.in).

## Planned developer workflow

| Action | Planned command |
|---|---|
| Format/lint | `ruff format --check .` and `ruff check .` |
| Bootstrap test suite | `python -m unittest discover -s tests -v` |
| Build/run example | `docker compose run --build --rm review demo` |
| Inspect a run | `review status <run-id>` |
| Export audit records | `review export <run-id>` |

The bootstrap has no third-party runtime dependencies. Lock dependencies when scanner, OCR, and database integration introduces them. The Compose target should include migrations and dependency readiness checks by the end-to-end milestone.

## Troubleshooting

- **Scanner held:** inspect verdict, engine and signature versions, configured limits, and the input digest in the receipt. Re-run scanning after correcting the dependency.
- **Slow extraction:** measure time and memory on representative pages, tune bounded worker count and render resolution, and keep the original attempt receipts.
- **Wrong table alignment:** inspect original and deskewed regions, column header paths, continuation links, and unit scale.
- **Stale or incomplete search:** compare candidate index IDs with committed chunks and inspect the active revision. Reconcile before publishing.
- **Failed acceptance:** record the gate, fixture identifier, expected and actual result, versions, and the next reproducible check using synthetic or suitably redacted evidence.

## Use the application

1. Set a local database password using `PROJECT0_DB_PASSWORD`. Create `inputs/` or set `PROJECT0_INPUT_DIR` to an approved absolute path. The container mounts this input directory read-only. Review artifacts and the database persist in named volumes.
2. Run `docker compose run --build --rm review demo` to exercise the synthetic workflow. To use the approved input, run `docker compose run --rm review run /inputs/review.eml`.
3. Use the returned source ID for `review ask`. Use the run ID for `review status` or `review export <run-id> --format markdown`. Prefix these commands with `docker compose run --rm` in the containerized workflow.
4. Use `review process <scan-id> --page 1 --page 2` to pilot selected physical pages. Run without page filters to resume or finish the same revision. DPI, OCR language, and tool version changes create a new revision.
5. Keep the scanner signatures current by rebuilding with the refreshed official base image and checking `clamscan --version`. Runtime scanning has no external network route with the default Compose configuration.

By default queries use PostgreSQL full-text search plus deterministic lexical vectors and an exact extractive fallback. A direct, approved host deployment can select installed local Ollama models via `PROJECT0_EMBED_MODEL` and `PROJECT0_ANSWER_MODEL`. The application checks the local model inventory before sending evidence. Host mode contacts loopback and the optional Compose mode contacts the Ollama service on the internal network. The base Compose deployment runs without a model service. See [Ollama API](https://docs.ollama.com/api).

## Independent reference format

Store the reference separately from source material and outside version control. `review evaluate <source-id> <reference.json>` accepts a JSON object with a `cases` array. A case contains a unique `id`, `question`, optional expected `status` and expected `claims`. Each claim identifies `kind`, either exact `text` or `normalized_value` and optional `unit`, and one or more expected `citations`. For PDF evidence, match `physical_page` and optionally the precise `bbox`. An expected abstention has `status: "abstained"` and `claims: []`.

The evaluator does not feed expected answers into retrieval or generation. The synthetic demo validates a direct cited lookup and an unrelated question. It does not establish acceptance of any private assessment data.

For a deterministic calculation with independently selected source operands, use `review calculate <source-id> "<question>" --operation difference --operand 'p1:1=£125' --operand 'p1:2=£100'`. The values must appear literally in those persisted units. The reviewer chooses the scope and period before selecting operands.

An optional `pages` array in the grading reference enables independent document coverage scoring. Each item has a physical `page` number and the complete required `units` list. An expected unit has `kind` and exact `text`, with optional `bbox`. The evaluator reports missing and unexpected pages, unit counts, precision, recall and F1 separately from answer grading.

For an approved local acceptance run, mount the email and independent reference in the read-only input directory and use `docker compose run --rm review run /inputs/review.eml --reference /inputs/reference.json`. The command records an aggregate run receipt in addition to stage and answer receipts. The reference is read only by the evaluator after publication. A passing comparison from a supplied reference covers the fields in that reference. The release checklist still records runtime recovery and independent evidence coverage separately.

Use `review locate <source-id> <evidence-id>` to inspect the canonical unit, its region, structured financial facts, and the relative path to the stored page image or EML. Pass the answer's `--revision` when opening evidence from an older run. Calculation exports include the operation and the operands used.

Use `review questions <delivery-id> --expected 9` to inspect the numbered questions from the current email without opening any attachment. Add `--questions-from-email --expected-questions 9` to `review run` to answer that list after a clean scan and publication. The selected questions include source spans and stay in the local run receipt. Adding an independent reference reuses completed answers to matching questions from the same pinned revision.

## Enable local semantic retrieval and model-assisted answers

The optional `compose.ai.yaml` overlay uses a local Ollama container with cloud features disabled. Preload its model volume in a container that has no assessment input mounted. This one-time download requires internet access.

```text
docker volume create project0-ollama-models
docker run --name project0-model-loader -d -e OLLAMA_NO_CLOUD=1 -v project0-ollama-models:/root/.ollama ollama/ollama:0.40.25
docker exec project0-model-loader ollama pull all-minilm:latest
docker exec project0-model-loader ollama pull qwen2.5:1.5b
docker stop project0-model-loader
```

Run the assessment on the isolated Compose network:

```text
docker compose -f compose.yaml -f compose.ai.yaml run --build --rm review run /inputs/review.eml --questions-from-email --expected-questions 9 --reference /inputs/reference.json
```

You can configure different installed local models with `PROJECT0_EMBED_MODEL` and `PROJECT0_ANSWER_MODEL`. The embedding model must supply 384 dimensions. The small defaults are a starting point for measured evaluation. Use the independent reference to select the final models. See the [Ollama Docker image](https://hub.docker.com/r/ollama/ollama) and [local-only mode documentation](https://docs.ollama.com/faq).

For full private grading, declare `expected_question_count` and `expected_page_count` in the reference. When a run extracts the email questions, the declared reference questions must match that list in order and text after whitespace normalization. To grade structure and provenance, a page unit may include nested `unit` fields (for example table column headings and normalized amounts) and nested `citation` fields (for example a continued table's original header page). A claim may include its expected operation and operands under `calculation`. A reference that declares pages but supplies no page evidence is reported as incomplete.

## Review acceptance gates

Run `review audit <pipeline-run-id> --expected-pages 254 --expected-questions 9` to produce an acceptance receipt. It checks the saved clean scan and page census, independent document scoring, persisted evidence and chunk counts, independent answer scoring, and recovery evidence. A held run records its scanner diagnostic and unproven gates.

For the recovery gate, supply `--recovery-proof <proof.json>`. The proof file's `runtime` object identifies the run's `extractor`, `pymupdf`, `qpdf`, `tesseract`, and `scanner_version`. Its `checks` object contains one result each for `scanner_hold`, `resume`, `duplicate_delivery`, `failed_publication`, `restart_readback`, `unseen_grounded_answer`, and `unseen_abstention`. Each result has `status`, a local `artifact` path relative to the proof directory, and `sha256` from the observed check report. Keep these artifacts private. The audit verifies runtime identity and artifact integrity.
