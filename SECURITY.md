# Security and data handling

## Trust boundaries

- Treat incoming email, HTML, attachments, OCR output and model text as untrusted input. Preserve source content as data and avoid executing embedded instructions.
- Keep decoded attachments in quarantine and grant parser access only after a complete clean scan tied to the same bytes. Scanner failure keeps the attachment held.
- Run parsing and OCR workers with limited privileges and access. Limit size, time and concurrency. Keep source originals immutable and log stage outcomes with stable IDs.
- Keep source data and inference local by default. Obtain approval for any external processing of this dataset. Store credentials in approved local configuration or a secret store.
- Restrict access to originals, derivatives, grading references and reports. Agree on retention and deletion with the data owner. Logs should carry identifiers and diagnostics without source text or secrets.

## Public repository

Use synthetic examples for tests, issues, pull requests, and documentation. Keep real email, PDFs, extracted text, images, outputs, independent grading data, secret configuration, and local database dumps outside version control. Review staged changes before pushing. If sensitive content is exposed, restrict further access where possible, alert the data owner, and rotate affected credentials.

## Reporting a concern

Report suspected security issues privately to a repository maintainer through an established contact channel. Use GitHub private vulnerability reporting if the maintainer has enabled it. Include the affected component, impact, version and synthetic reproduction details. Avoid including credentials or source material in the report.
