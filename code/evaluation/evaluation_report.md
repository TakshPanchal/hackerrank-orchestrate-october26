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
| Step precision | 99.4% |
| Step recall | 89.6% |
| Step F1 | 94.3% |
| Target F1 (ignoring evidence) | 94.8% |
| Evidence accuracy (aligned steps) | 99.4% |
| Sequence accuracy | 46.9% |
| Exact row accuracy | 46.9% |

Positional field accuracy: step number 90.2%, phase 90.2%, system 77.2%, resource 77.2%, operation 79.8%, state 79.8%, evidence 89.1%.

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
| 8 | Globally resolve unique deletion-worker primary-account targets and surface ambiguity diagnostics | 100.0% | 92.8% | 92.8% |
| 9 | Narrow ambiguous primary-account candidates with matching participant-visible workflow result | 100.0% | 94.3% | 94.8% |

Additional positional cross-service export linking was tested and reverted: it reduced target F1 to 53.0% because independent service export lists are not reliably co-indexed. The retained deletion-worker status-result soft tie-breaker improves recall by 3.1 points and step F1 by 1.5 points. Its known trade-off is case_31: it selects the correct account resource but cites the covered SQL absence proof (`evidence_54`) rather than the gold tombstone evidence (`evidence_51`), reducing sample precision to 99.4%.

## Known failure classes

1. Eleven PNG evidence files are skipped because no dependable local OCR dependency is bundled. This misses links visible only in administrative screenshots.
2. Some absence proofs require an identity-to-resource catalog relationship that is not present in the same record; a snapshot establishes coverage but does not identify which absent row belongs to the subject.
3. Activity results are intentionally treated as workflow claims rather than physical proof, so activity-only cases are marked with diagnostics instead of accepting potentially stale completion claims.
4. PDF layout extraction works for simple attachment text but does not reconstruct every multi-record tabular document.
