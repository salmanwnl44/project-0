# project-0

Project-0 is a planned local document intelligence pipeline. It takes an approved email export, scans its PDF attachment, extracts financial evidence, and answers questions with citations and reproducible calculations.

**Status:** local command-line pipeline implemented. Synthetic checks cover the main workflow. The supplied assessment dataset and independent grading gates remain open.

## Documentation

| Document | What it covers |
|---|---|
| [Implementation plan](docs/PLAN.md) | Build order, same-day schedule, dependencies, release gates |
| [System design](docs/DESIGN.md) | Pipeline, storage contracts, CLI, and recovery |
| [AI design](docs/AI.md) | Model roles, retrieval, claim verification, and evaluation |
| [Work environment](docs/DEVELOPMENT.md) | Local setup, configurations, commands, and diagnostics |
| [Test and acceptance plan](docs/TEST_PLAN.md) | Fixture tests, independent scoring, and demo |
| [Security](SECURITY.md) | Trust boundaries, data handling, and private reporting |
| [Contributing](CONTRIBUTING.md) | Git workflow, review, and handoff |
| [Code of conduct](CODE_OF_CONDUCT.md) | Standards and incident handling |
| [Agent instructions](AGENTS.md) | Repository-specific guidance for coding agents |

This repository is public. Use synthetic examples in commits, CI, issues, and pull requests. Keep real source material, extracted evidence, independent references, credentials, and runtime artifacts in approved local storage.

## Run the bootstrap

From PowerShell in a checkout:

```powershell
$env:PYTHONPATH = 'src'
python -m review_pipeline doctor --json
python -m unittest discover -s tests -v
python -m review_pipeline ingest tests/fixtures/synthetic.eml --work-dir artifacts
```

The synthetic attachment exercises quarantine only. It is not a usable PDF.

## Run the containerized demo

Use a Docker Compose host and a writable checkout. Create an empty `inputs` directory or point `PROJECT0_INPUT_DIR` to an approved existing input directory. Set `PROJECT0_DB_PASSWORD` locally, then run:

```text
docker compose run --build --rm review demo
```

For an approved local email mounted read-only at `/inputs/review.eml`:

```text
docker compose run --rm review run /inputs/review.eml --question "What does the report say about net revenue?"
```

The `run` command records the ingest, scanner, extraction, and published revision outputs. Use the returned source ID with `review ask` and a run ID with `review export`. See [Work environment](docs/DEVELOPMENT.md) for setup, model options, and the reference manifest.
