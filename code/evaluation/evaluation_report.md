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
| Status accuracy | 62.5% |
| Step precision | 77.9% |
| Step recall | 49.2% |
| Step F1 | 60.3% |
| Target F1 (ignoring evidence) | 67.3% |
| Evidence accuracy (aligned steps) | 89.6% |
| Sequence accuracy | 12.5% |
| Exact row accuracy | 12.5% |

Positional field accuracy: step number 59.6%, phase 52.3%, system 34.2%, resource 34.2%, operation 39.4%, state 40.9%, evidence 52.8%.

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
| 2 | Decode SQL JSON payloads; parse PDF layout text; support trace identifier propagation | 21.9% | 31.6% | 37.2% |
| 3 | Expand multilingual inflections; infer compound resource prefixes; ignore activity claims as physical state | 62.5% | 60.3% | 67.3% |

Further deterministic changes were stopped after inspecting the remaining failures because the missing links depend on screenshot-only text or evidence records that establish an absence by snapshot coverage without carrying the identity-to-resource link.

## Known failure classes

1. Eleven PNG evidence files are skipped because no dependable local OCR dependency is bundled. This misses links visible only in administrative screenshots.
2. Some absence proofs require an identity-to-resource catalog relationship that is not present in the same record; a snapshot establishes coverage but does not identify which absent row belongs to the subject.
3. Activity results are intentionally treated as workflow claims rather than physical proof, so activity-only cases are marked with diagnostics instead of accepting potentially stale completion claims.
4. PDF layout extraction works for simple attachment text but does not reconstruct every multi-record tabular document.
