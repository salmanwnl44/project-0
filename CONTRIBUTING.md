# Contributing

Follow the [code of conduct](CODE_OF_CONDUCT.md) and [data handling rules](SECURITY.md). Start from the [build plan](docs/PLAN.md) and [work environment](docs/DEVELOPMENT.md).

1. Write or pick an issue with a deliverable, acceptance condition, and impacted stage. Use synthetic examples in public issues.
2. Branch from current `main`. Keep changes focused and record design or configuration changes in the matching documentation.
3. Run relevant format, lint and test checks. Use synthetic fixtures for committed regression tests. Record tool or model versions and any verification gaps.
4. Open a pull request with the user-visible outcome, affected contracts, failure and restart behavior, verification results, and a link to the issue. Keep any private run report in its approved location.
5. Review for evidence correctness, data handling, restart safety, reproducibility, and scope. Resolve review findings before merging.

A handoff includes the current stage, last confirmed outcome, exact blocker or next check, and the run or receipt identifier. An implementation milestone closes when its acceptance evidence is available.
