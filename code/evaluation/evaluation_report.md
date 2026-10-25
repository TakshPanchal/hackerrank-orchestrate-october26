# Evaluation Report

## Public sample results

All metrics below were produced with:

```bash
python3 code/main.py --sample --model MODEL --out sample_predictions_MODEL.csv --workers 6
python3 code/evaluation/score.py --pred sample_predictions_MODEL.csv --details
```

| Model | Cases | Status accuracy | Step precision | Step recall | Step F1 | Target F1 | Evidence accuracy | Sequence accuracy | Exact row accuracy |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Haiku | 32 | 96.9% | 68.8% | 68.4% | 68.6% | 70.1% | 97.8% | 15.6% | 15.6% |
| Sonnet | 32 | 100.0% | 95.6% | 79.3% | 86.7% | 86.7% | 100.0% | 28.1% | 28.1% |

Sonnet positional field accuracy was: `step_no` 82.9%, `phase` 82.9%, `system_id` 57.0%, `resource_id` 58.5%, `operation` 65.3%, `state` 66.3%, and `evidence_id` 82.9%. The lower resource/system field scores are concentrated in logical-system naming versus SQL physical-store names and incomplete retained-record coverage.

## Additional runnable cases

Run `python3 code/evaluation/custom_cases.py` to execute these deterministic response-boundary cases. The observed result was `PASS` for all three.

| Case | Input | Expected output | Actual result |
|---|---|---|---|
| Non-deletion request | `NOT_APPLICABLE` with no steps | Empty valid step list | PASS; status retained and no violations |
| Completed proof | `COMPLETE` with a cited `VERIFY_RECORD_ABSENT` | One numbered verification step | PASS; canonical phase/state and step number |
| Incomplete data flow | Finding plus `DISABLE_DATA_FLOW` and `DELETE_RECORD` supplied out of order | Finding, then flow remediation, then record remediation | PASS; canonical ordering applied |

## Iteration history

1. **Initial Haiku investigation:** 70.1% target F1. The public diffs showed that the model sometimes emitted physical SQL table names as `system_id`, confused `REPORT_EXPOSED_PII` with a remaining-record finding, and omitted preservation checks for retained audit records.
2. **Contract repair hardening:** Some model responses put proof citations on future remediation steps. The harness now validates model output, makes the required single repair call with the violation list, then deterministically removes citations from non-finding steps in incomplete cases because the output contract requires those values to be empty. Contract tests cover the boundary.
3. **Sonnet comparison:** Target F1 increased from 70.1% to 86.7%, and status accuracy from 96.9% to 100.0%. Remaining failures include logical-system naming for replica evidence, missing account/retention verification steps, and a few category-treatment mistakes (for example anonymization versus deletion). Sonnet's measured 518-case projection exceeded the USD 25 hard gate, so it was not used for a full evaluation.
