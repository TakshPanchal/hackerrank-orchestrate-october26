# Deterministic rules-engine evaluation

## Public sample evaluation

Command:

```bash
python3 code/main.py --sample --out sample_predictions.csv
python3 code/evaluation/score.py --pred sample_predictions.csv
```

| Metric | Result |
|---|---:|
| Cases | 32 |
| Status accuracy | 100.0% |
| Step precision | 100.0% |
| Step recall | 85.0% |
| Step F1 | 91.9% |
| Target F1 (ignoring evidence) | 91.9% |
| Evidence accuracy (aligned steps) | 100.0% |
| Sequence accuracy | 37.5% |
| Exact row accuracy | 37.5% |

Positional field accuracy: step number 85.0%, phase 85.0%, system 65.3%, resource 65.3%, operation 70.5%, state 70.5%, evidence 84.5%.

## Runnable custom cases

Run `python3 code/evaluation/custom_cases.py`.

| Case | Input | Expected | Actual |
|---|---|---|---|
| Multilingual deletion | `Solicito la eliminación permanente de mi cuenta.` | authorized | authorized |
| Negated deletion | `Do not delete my account; I only need a password reset.` | not authorized | not authorized |
| Restore risk | `BACKUP_ARCHIVE`, `RESTORABLE` | report risk → block restore → verify blocked | same |
| Tombstone | `ACCOUNT_TOMBSTONE`, `REDACTED` | verify redacted only | same |

## Iterations

| Iteration | Change | Status accuracy | Step F1 | Target F1 |
|---|---|---:|---:|---:|
| 1 | Initial normalized parser and policy pass | 21.9% | 31.6% | 37.2% |
| 2 | Decode SQL JSON payloads and parse PDF layout text | 21.9% | 31.6% | 37.2% |
| 3 | Expand multilingual inflections; infer compound resource prefixes; ignore activity claims as physical state | 62.5% | 60.3% | 67.3% |
| 4 | Trace completion parsing, handover identity repair, source-resource graph links | 84.4% | 77.6% | 87.4% |
| 5 | Suppress lookup-start pseudo-states and tighten multilingual non-deletion intent | 87.5% | 81.1% | 87.3% |
| 6 | Parse pipe-delimited and cloud-runtime nested-message logs; all log files now yield normalized observations | 87.5% | 81.1% | 87.3% |
| 7 | Permit stable user IDs in redacted records, recognize confirmation requests, propagate trace PII, and use newest profile lookup | 100.0% | 91.9% | 91.9% |

Additional positional cross-service export linking was tested and reverted: it reduced target F1 to 53.0% because independent service export lists are not reliably co-indexed. Remaining deterministic changes plateaued on missing identity-to-absence links and screenshot-only facts.

## Known failure classes

1. Eleven PNG evidence files are skipped because no dependable local OCR dependency is bundled. This misses links visible only in administrative screenshots.
2. Some absence proofs require an identity-to-resource catalog relationship that is not present in the same record; a snapshot establishes coverage but does not identify which absent row belongs to the subject.
3. Activity results are intentionally treated as workflow claims rather than physical proof, so activity-only cases are marked with diagnostics instead of accepting potentially stale completion claims.
4. PDF layout extraction works for simple attachment text but does not reconstruct every multi-record tabular document.
