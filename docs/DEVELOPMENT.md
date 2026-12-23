# Work environment

The commands and settings below are the implementation target. The bootstrap and application commands become usable as their milestones land.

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
| `PROJECT0_SCANNER_ENDPOINT` | Configured local scanner |
| `PROJECT0_MODEL_DIR` | Local OCR, embedding, and inference assets |
| `PROJECT0_LOG_LEVEL` | Diagnostic verbosity with source text redacted |
| `PROJECT0_MAX_WORKERS` | Bounded parallel page processing |

Validate required settings and tool availability at startup. Keep local overrides and credentials out of version control. Print diagnostic codes and readiness status without printing secret values.

## Planned developer workflow

| Action | Planned command |
|---|---|
| Format/lint | `ruff format --check .` and `ruff check .` |
| Unit and synthetic integration tests | `python -m pytest` |
| Build/run example | `docker compose run --build --rm review demo` |
| Inspect a run | `review status <run-id>` |
| Export audit records | `review export <run-id>` |

The first bootstrap PR should deliver `pyproject.toml`, a dependency lock, a synthetic fixture, an environment smoke check, and a minimal CLI. The Compose target should include migrations and dependency readiness checks by the end-to-end milestone.

## Troubleshooting

- **Scanner held:** inspect verdict, engine and signature versions, configured limits, and the input digest in the receipt. Re-run scanning after correcting the dependency.
- **Slow extraction:** measure time and memory on representative pages, tune bounded worker count and render resolution, and keep the original attempt receipts.
- **Wrong table alignment:** inspect original and deskewed regions, column header paths, continuation links, and unit scale.
- **Stale or incomplete search:** compare candidate index IDs with committed chunks and inspect the active revision. Reconcile before publishing.
- **Failed acceptance:** record the gate, fixture identifier, expected and actual result, versions, and the next reproducible check using synthetic or suitably redacted evidence.
