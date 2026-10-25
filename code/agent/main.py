"""One tool-using Claude investigation per deletion-audit request."""
from __future__ import annotations

import argparse
import json
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Any

from common.dataset import Request, identity_index, load_manifest, load_rules, read_csv
from common.llm import ClaudeCLI, LLMError, summarize_ledger
from common.paths import DATASET_DIR, REPO_ROOT
from common.steps import OPERATIONS, Step, order_steps, validate_row, write_output
from evaluation.score import render, score

AGENT_DIR = Path(__file__).resolve().parent
SYSTEM_PROMPT = (AGENT_DIR / "prompts" / "system.md").read_text(encoding="utf-8")
CACHE_DIR = AGENT_DIR / "cache"
LEDGER_DIR = AGENT_DIR / "ledger"
USAGE_REPORT = REPO_ROOT / "code" / "evaluation" / "usage_report.md"
SAMPLE_GOLD = DATASET_DIR / "sample_output.csv"
MAX_TOTAL_COST_USD = 25.0
WEAK_TARGET_F1 = 0.80

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["status", "steps"],
    "properties": {
        "status": {"type": "string", "enum": ["COMPLETE", "INCOMPLETE", "NOT_APPLICABLE"]},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["system_id", "resource_id", "operation", "evidence_id"],
                "properties": {
                    "system_id": {"type": "string", "minLength": 1},
                    "resource_id": {"type": "string", "minLength": 1},
                    "operation": {"type": "string", "enum": list(OPERATIONS)},
                    "evidence_id": {"type": "string"},
                },
            },
        },
    },
}


def _format_identity(request: Request) -> str:
    index = identity_index()
    user_id = index.resolve_email(request.email)
    if user_id is None:
        raise ValueError(f"could not resolve request email for {request.case_id}")
    identity = index[user_id]
    identifiers = [asdict(identifier) for identifier in identity.identifiers]
    return json.dumps({"resolved_user_id": user_id, "identifiers": identifiers}, ensure_ascii=False, indent=2)


def _rules_table() -> str:
    return json.dumps(list(load_rules()), ensure_ascii=False, indent=2)


def _operation_table() -> str:
    return json.dumps(
        [{"operation": operation, "phase": phase, "state": state} for operation, (phase, state) in OPERATIONS.items()],
        indent=2,
    )


def _manifest() -> str:
    return json.dumps(
        [
            {
                "file_id": row["file_id"],
                "path": row["file_path"],
                "origin": row["origin"],
                "captured_at": row["captured_at"],
            }
            for row in load_manifest()
        ],
        ensure_ascii=False,
        indent=2,
    )


def case_prompt(request: Request) -> str:
    """Supply deterministic case context while leaving all judgments to Claude."""
    return f"""# Assigned case

Investigate this case yourself with tools. Do not assume that a reported workflow result proves deletion.

```json
{json.dumps(asdict(request), ensure_ascii=False, indent=2)}
```

## Resolved identity (search every value, including historical values and hashes)

```json
{_format_identity(request)}
```

## Deletion rules

```json
{_rules_table()}
```

## Allowed operations (the harness supplies phase/state/order)

```json
{_operation_table()}
```

## Evidence manifest

Only inspect a file if its `captured_at` is at or before this case's `audit_at` (`{request.audit_at}`). Paths are relative to your working directory, which is the `dataset/` directory.

```json
{_manifest()}
```

Inspect `system_activity.csv`, relevant evidence files, and other participant-visible datasets as needed. Return the complete structured decision for `{request.case_id}`.
"""


def normalize_response(raw: object) -> tuple[str, list[dict[str, object]], list[str]]:
    """Canonicalize only format/order; report model-output contract violations."""
    if not isinstance(raw, dict):
        return "INVALID", [], ["response must be a JSON object"]
    status = raw.get("status")
    raw_steps = raw.get("steps")
    violations: list[str] = []
    if not isinstance(status, str):
        violations.append("status must be a string")
        status = "INVALID"
    if not isinstance(raw_steps, list):
        return status, [], violations + ["steps must be a list"]

    steps: list[Step] = []
    for index, raw_step in enumerate(raw_steps, start=1):
        if not isinstance(raw_step, dict):
            violations.append(f"step {index} must be an object")
            continue
        expected = {"system_id", "resource_id", "operation", "evidence_id"}
        if set(raw_step) != expected:
            violations.append(f"step {index} keys must be {sorted(expected)}")
            continue
        values = {key: raw_step[key] for key in expected}
        if not all(isinstance(value, str) for value in values.values()):
            violations.append(f"step {index} values must be strings")
            continue
        if not values["system_id"] or not values["resource_id"]:
            violations.append(f"step {index} system_id and resource_id must be non-empty")
            continue
        if values["operation"] not in OPERATIONS:
            violations.append(f"step {index} unknown operation {values['operation']!r}")
            continue
        steps.append(Step(**values))

    if violations:
        return status, [], violations
    ordered = order_steps(steps)
    return status, ordered, validate_row(status, ordered)


def canonicalize_repaired_response(raw: object) -> tuple[str, list[dict[str, object]], list[str]]:
    """Apply the contract-mandated empty future citations after the one repair."""
    if not isinstance(raw, dict) or raw.get("status") != "INCOMPLETE" or not isinstance(raw.get("steps"), list):
        return normalize_response(raw)
    corrected = dict(raw)
    corrected_steps: list[object] = []
    for step in raw["steps"]:
        if isinstance(step, dict) and step.get("operation") in OPERATIONS:
            phase, _ = OPERATIONS[step["operation"]]
            if phase != "FINDING":
                step = {**step, "evidence_id": ""}
        corrected_steps.append(step)
    corrected["steps"] = corrected_steps
    return normalize_response(corrected)


def _repair_prompt(request: Request, raw: object, violations: list[str]) -> str:
    return f"""Your prior structured response for `{request.case_id}` violated the output contract.

Validation violations:
```json
{json.dumps(violations, ensure_ascii=False)}
```

Prior response:
```json
{json.dumps(raw, ensure_ascii=False)}
```

Return a complete corrected structured response. Preserve your evidence-grounded investigation and correct the stated violations. Re-check evidence-time cutoff and citation rules."""


def investigate_case(
    request: Request,
    *,
    model: str,
    ledger: Path,
    cache_dir: Path,
    max_budget_usd: float,
) -> tuple[str, tuple[str, list[dict[str, object]]]]:
    """Run the only non-deterministic step and permit exactly one repair call."""
    client = ClaudeCLI(ledger, cache_dir=cache_dir, purpose="deletion-audit-agent")
    call_args = {
        "system": SYSTEM_PROMPT,
        "model": model,
        "json_schema": RESPONSE_SCHEMA,
        "tools": ["Read", "Grep", "Glob", "Bash"],
        "allowed_tools": ["Read", "Grep", "Glob", "Bash(sqlite3:*)", "Bash(pdftotext:*)"],
        "cwd": DATASET_DIR,
        "add_dirs": [DATASET_DIR],
        "max_budget_usd": max_budget_usd,
    }
    result = client.complete(case_prompt(request), label=f"{request.case_id}: initial", **call_args)
    status, steps, violations = normalize_response(result.structured)
    if not violations:
        return request.case_id, (status, steps)

    repaired = client.complete(
        _repair_prompt(request, result.structured, violations),
        label=f"{request.case_id}: repair",
        **call_args,
    )
    status, steps, violations = canonicalize_repaired_response(repaired.structured)
    if violations:
        raise ValueError(f"{request.case_id} response remains invalid after repair: {violations}")
    return request.case_id, (status, steps)


def run_cases(
    requests: list[Request],
    *,
    model: str,
    workers: int,
    ledger: Path,
    cache_dir: Path,
    max_budget_usd: float,
) -> dict[str, tuple[str, list[dict[str, object]]]]:
    """Investigate independent cases concurrently, retaining deterministic output order later."""
    ledger.parent.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    rows: dict[str, tuple[str, list[dict[str, object]]]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(
                investigate_case,
                request,
                model=model,
                ledger=ledger,
                cache_dir=cache_dir,
                max_budget_usd=max_budget_usd,
            ): request.case_id
            for request in requests
        }
        for future in as_completed(futures):
            case_id, row = future.result()
            rows[case_id] = row
    if len(rows) != len(requests):
        raise RuntimeError(f"expected {len(requests)} rows, received {len(rows)}")
    for case_id, (status, steps) in rows.items():
        violations = validate_row(status, steps)
        if violations:
            raise ValueError(f"{case_id} output violates contract: {violations}")
    return rows


def _fresh_ledger(name: str) -> Path:
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    ledger = LEDGER_DIR / f"{name}.jsonl"
    ledger.unlink(missing_ok=True)
    return ledger


def _sample_ledger(name: str) -> Path:
    """Keep an interrupted sample's measured costs while cached cases finish."""
    ledger = LEDGER_DIR / f"{name}.jsonl"
    return ledger if ledger.exists() else _fresh_ledger(name)


def _ledger_cost(ledger: Path) -> float:
    if not ledger.exists():
        return 0.0
    return sum(json.loads(line).get("cost_usd", 0.0) for line in ledger.read_text(encoding="utf-8").splitlines() if line)


def _write_usage_report(ledger: Path, requests: int, *, heading: str, projection: float | None = None) -> None:
    text = f"# LLM Usage Report\n\n{heading}\n\n" + summarize_ledger(ledger, requests) + "\n"
    if projection is not None:
        text += f"\nProjected 518-case model cost from this {requests}-case sample: **${projection:.4f}**.\n"
    USAGE_REPORT.write_text(text, encoding="utf-8")


def _combine_ledgers(name: str, ledgers: list[Path]) -> Path:
    """Create one fresh report ledger from the measured calibration attempts."""
    combined = _fresh_ledger(name)
    with combined.open("w", encoding="utf-8") as handle:
        for ledger in ledgers:
            if ledger.exists():
                handle.write(ledger.read_text(encoding="utf-8"))
    return combined


def _sample_output_path(model: str) -> Path:
    return REPO_ROOT / f"sample_predictions_{model}.csv"


def run_sample(
    args: argparse.Namespace, *, model: str, ledger_name: str, cache_scope: str = "sample"
) -> tuple[dict[str, Any], Path, float]:
    ledger = _sample_ledger(ledger_name)
    rows = run_cases(
        load_sample_requests(),
        model=model,
        workers=args.workers,
        ledger=ledger,
        cache_dir=CACHE_DIR / cache_scope / model,
        max_budget_usd=args.max_budget_usd,
    )
    output = _sample_output_path(model)
    write_output(rows, output)
    result = score(read_output_safe(output), read_output_safe(SAMPLE_GOLD))
    projection = _ledger_cost(ledger) * len(load_full_requests()) / len(rows)
    _write_usage_report(ledger, len(rows), heading=f"Sample run using `{model}`.", projection=projection)
    print(f"\n## {model} sample metrics\n")
    print(render(result))
    print(f"\nMeasured cost: ${_ledger_cost(ledger):.4f}; projected 518-case cost: ${projection:.4f}")
    return result, ledger, projection


def load_sample_requests() -> list[Request]:
    from common.dataset import load_requests

    return load_requests(sample=True)


def load_full_requests() -> list[Request]:
    from common.dataset import load_requests

    return load_requests(sample=False)


def read_output_safe(path: Path) -> dict[str, tuple[str, list[dict[str, object]]]]:
    from common.steps import read_output

    return read_output(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true", help="run the 32 public sample cases only")
    parser.add_argument("--out", type=Path, help="output CSV path (default: output.csv or sample_predictions_<model>.csv)")
    parser.add_argument("--model", choices=("haiku", "sonnet"), default="haiku")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-budget-usd", type=float, default=0.20)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if args.max_budget_usd <= 0:
        parser.error("--max-budget-usd must be positive")

    if args.sample:
        run_sample(args, model=args.model, ledger_name=f"sample-{args.model}")
        if args.out and args.out.resolve() != _sample_output_path(args.model):
            shutil.copyfile(_sample_output_path(args.model), args.out)
        return 0

    # Cost gate: calibrate Haiku first and only pay for a Sonnet sample when
    # Haiku's public target F1 is below the documented quality threshold.
    candidates: list[tuple[str, dict[str, Any], float]] = []
    calibration_ledgers: list[Path] = []
    haiku_result, haiku_ledger, haiku_projection = run_sample(
        args, model="haiku", ledger_name="calibration-haiku", cache_scope="calibration"
    )
    candidates.append(("haiku", haiku_result, haiku_projection))
    calibration_ledgers.append(haiku_ledger)
    if haiku_result["target_f1"] < WEAK_TARGET_F1:
        sonnet_result, sonnet_ledger, sonnet_projection = run_sample(
            args, model="sonnet", ledger_name="calibration-sonnet", cache_scope="calibration"
        )
        candidates.append(("sonnet", sonnet_result, sonnet_projection))
        calibration_ledgers.append(sonnet_ledger)

    model, _, projection = max(candidates, key=lambda candidate: (candidate[1]["target_f1"], candidate[1]["exact_row_accuracy"]))

    calibration_ledger = _combine_ledgers("calibration-gate", calibration_ledgers)
    metric_sections = "\n\n".join(f"## {name} sample metrics\n\n{render(result)}" for name, result, _ in candidates)
    _write_usage_report(
        calibration_ledger,
        len(load_sample_requests()),
        heading=f"Cost-gate calibration. Selected `{model}` by public target F1.\n\n{metric_sections}",
        projection=projection,
    )
    if projection > MAX_TOTAL_COST_USD:
        print(
            f"Cost gate stopped the full run: selected {model} projects ${projection:.4f}, "
            f"above ${MAX_TOTAL_COST_USD:.2f}."
        )
        return 2

    ledger = _fresh_ledger(f"full-{model}")
    rows = run_cases(
        load_full_requests(),
        model=model,
        workers=args.workers,
        ledger=ledger,
        cache_dir=CACHE_DIR / "full" / model,
        max_budget_usd=args.max_budget_usd,
    )
    output = args.out or REPO_ROOT / "output.csv"
    write_output(rows, output)
    _write_usage_report(ledger, len(rows), heading=f"Final full run using `{model}`.")
    print(f"Wrote {len(rows)} validated rows to {output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except LLMError as exc:
        raise SystemExit(f"Claude CLI failed: {exc}") from exc
