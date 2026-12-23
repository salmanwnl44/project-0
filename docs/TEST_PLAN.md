# Test and acceptance plan

## Test layers

| Layer | Coverage | Evidence |
|---|---|---|
| Unit | MIME chronology and body deduplication, page IDs, coordinate transforms, amount normalization, decimal calculations, chunk links, claim schema and abstention | Automated synthetic tests |
| Integration | Scanner gates, clean and held attachments, durable readback, duplicate delivery, page resume, two-way index reconciliation, citations after restart | Stage receipts and database/index census |
| End to end | Approved fixture and independent unseen fixture through the same CLI | Reproducible run with build, input and model identifiers |
| Independent grading | Complete physical pages and required readable units, contextual links, question claims, arithmetic, and evidence references | Versioned reference, comparison output and reviewer disposition |

## Negative and recovery matrix

| Case | Expected outcome |
|---|---|
| Scanner unavailable, times out, rejects input, or hits a size limit | Input remains held. No parse receipt or eligible revision. |
| Attachment changes after scan | Digest mismatch blocks extraction. |
| Corrupt input or missing page | Gap is visible. The candidate revision remains unpublished. |
| Worker interrupted midway | Completed durable checkpoints survive. Incomplete work is retried with a new receipt. |
| Transaction or index build fails | Queries still use the previous active revision, if one exists. |
| Byte-identical delivery repeats | Another attempt is recorded. Canonical evidence remains deduplicated. |
| Evidence is missing or inconsistent | Answer omits unsupported claims and reports which parts could not be verified. |
| Service restarts | The published revision and its original citation regions remain accessible. |

## Scoring protocol

1. Freeze the independent reference before scoring, with the physical page census, required unit and relation IDs, answer claims, source regions, and normalization rules. Keep it outside the corpus.
2. Compare extracted fields and citations against the source by exact value, context, and region under the frozen matching rules. Separate false additions from missing and incorrect items.
3. Report counts and rates, including correct required fields over all required fields, precision, recall, and F1 where applicable. Missing and abstained required fields stay in the denominator.
4. Compare each assessment question at claim level. Verify scope, period, units, signed amounts, calculations, and whether the cited region supports the claim.
5. Run unseen direct lookup, multi-evidence calculation, and insufficient-evidence cases. Report exact gate outcomes. Mark missing independent reference coverage as unproven.

## Demo order

Show scan and page receipts, open an original source region from a cited claim, rerun a calculation from recorded operands, restart and retrieve, run new input and questions, then show the independent evaluation report and any remaining gaps.
