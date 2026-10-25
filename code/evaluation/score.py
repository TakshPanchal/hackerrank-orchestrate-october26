"""Score predictions against a gold output CSV (default: dataset/sample_output.csv).

Usage:
    python3 code/evaluation/score.py --pred sample_predictions.csv [--gold dataset/sample_output.csv] [--details]

Metrics
- status accuracy: deletion_status matches.
- step precision/recall/F1: multiset match on the full step (phase, system, resource, operation, state, evidence).
- target F1: same, ignoring evidence_id (did we find the right resources and actions?).
- field accuracy: gold step i vs predicted step i, per field.
- evidence accuracy: evidence_id agreement on steps whose (operation, system, resource) match.
- sequence accuracy: whole steps array identical (order included).
- exact row accuracy: status and sequence both identical.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.paths import DATASET_DIR  # noqa: E402
from common.steps import STEP_KEYS, read_output  # noqa: E402

FULL = ("phase", "system_id", "resource_id", "operation", "state", "evidence_id")
TARGET = ("phase", "system_id", "resource_id", "operation", "state")


def _tuples(steps, keys):
    return Counter(tuple(step.get(k) for k in keys) for step in steps)


def _prf(tp: int, n_pred: int, n_gold: int) -> tuple[float, float, float]:
    precision = tp / n_pred if n_pred else 1.0
    recall = tp / n_gold if n_gold else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def score(pred: dict, gold: dict) -> dict:
    cases = sorted(gold)
    metrics = Counter()
    field_hits = Counter()
    field_total = 0
    failures = []
    for case_id in cases:
        gold_status, gold_steps = gold[case_id]
        pred_status, pred_steps = pred.get(case_id, ("<missing>", []))
        metrics["cases"] += 1
        metrics["status_ok"] += pred_status == gold_status
        for keys, name in ((FULL, "full"), (TARGET, "target")):
            g, p = _tuples(gold_steps, keys), _tuples(pred_steps, keys)
            metrics[f"{name}_tp"] += sum((g & p).values())
            metrics[f"{name}_pred"] += sum(p.values())
            metrics[f"{name}_gold"] += sum(g.values())
        for index, gold_step in enumerate(gold_steps):
            field_total += 1
            pred_step = pred_steps[index] if index < len(pred_steps) else {}
            for key in STEP_KEYS:
                field_hits[key] += pred_step.get(key) == gold_step[key]
        pred_by_target = {(s["operation"], s["system_id"], s["resource_id"]): s for s in pred_steps}
        for gold_step in gold_steps:
            match = pred_by_target.get((gold_step["operation"], gold_step["system_id"], gold_step["resource_id"]))
            if match is not None:
                metrics["evidence_aligned"] += 1
                metrics["evidence_ok"] += match["evidence_id"] == gold_step["evidence_id"]
        same_sequence = [tuple(s.get(k) for k in STEP_KEYS) for s in pred_steps] == [
            tuple(s[k] for k in STEP_KEYS) for s in gold_steps
        ]
        metrics["sequence_ok"] += same_sequence
        metrics["exact_ok"] += same_sequence and pred_status == gold_status
        if not (same_sequence and pred_status == gold_status):
            failures.append((case_id, gold_status, pred_status, gold_steps, pred_steps))
    full = _prf(metrics["full_tp"], metrics["full_pred"], metrics["full_gold"])
    target = _prf(metrics["target_tp"], metrics["target_pred"], metrics["target_gold"])
    n = metrics["cases"]
    return {
        "cases": n,
        "status_accuracy": metrics["status_ok"] / n,
        "step_precision": full[0],
        "step_recall": full[1],
        "step_f1": full[2],
        "target_f1": target[2],
        "field_accuracy": {k: field_hits[k] / field_total if field_total else 1.0 for k in STEP_KEYS},
        "evidence_accuracy": metrics["evidence_ok"] / metrics["evidence_aligned"] if metrics["evidence_aligned"] else 1.0,
        "sequence_accuracy": metrics["sequence_ok"] / n,
        "exact_row_accuracy": metrics["exact_ok"] / n,
        "failures": failures,
    }


def render(result: dict) -> str:
    lines = [
        "| Metric | Value |",
        "|---|---|",
        f"| Cases | {result['cases']} |",
        f"| Status accuracy | {result['status_accuracy']:.1%} |",
        f"| Step precision | {result['step_precision']:.1%} |",
        f"| Step recall | {result['step_recall']:.1%} |",
        f"| Step F1 | {result['step_f1']:.1%} |",
        f"| Target F1 (ignoring evidence_id) | {result['target_f1']:.1%} |",
        f"| Evidence accuracy (aligned steps) | {result['evidence_accuracy']:.1%} |",
        f"| Sequence accuracy | {result['sequence_accuracy']:.1%} |",
        f"| Exact row accuracy | {result['exact_row_accuracy']:.1%} |",
        "",
        "| Field (positional) | Accuracy |",
        "|---|---|",
    ]
    lines += [f"| {k} | {v:.1%} |" for k, v in result["field_accuracy"].items()]
    return "\n".join(lines)


def render_failures(result: dict) -> str:
    out = []
    for case_id, gold_status, pred_status, gold_steps, pred_steps in result["failures"]:
        out.append(f"\n## {case_id}: gold={gold_status} pred={pred_status}")
        g = Counter(tuple(s[k] for k in FULL) for s in gold_steps)
        p = Counter(tuple(s.get(k) for k in FULL) for s in pred_steps)
        for step in sorted((g - p).elements()):
            out.append(f"  missing  {step}")
        for step in sorted((p - g).elements()):
            out.append(f"  extra    {step}")
        if g == p:
            out.append("  same steps, different order")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pred", type=Path, required=True)
    parser.add_argument("--gold", type=Path, default=DATASET_DIR / "sample_output.csv")
    parser.add_argument("--details", action="store_true", help="print per-case differences")
    args = parser.parse_args()
    result = score(read_output(args.pred), read_output(args.gold))
    print(render(result))
    if args.details:
        print(render_failures(result))


if __name__ == "__main__":
    main()
