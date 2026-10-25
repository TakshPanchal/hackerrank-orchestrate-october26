"""Output contract: allowed operations, canonical step ordering, CSV serialization."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

# Order matches the problem statement table; position defines in-phase rank.
OPERATIONS: dict[str, tuple[str, str]] = {
    "REPORT_REMAINING_RECORD": ("FINDING", "PRESENT"),
    "REPORT_EXPOSED_PII": ("FINDING", "PRESENT"),
    "REPORT_ACTIVE_DATA_FLOW": ("FINDING", "ACTIVE"),
    "REPORT_RESTORE_RISK": ("FINDING", "ACTIVE"),
    "DISABLE_DATA_FLOW": ("REMEDIATION", "DISABLED"),
    "BLOCK_RESTORE": ("REMEDIATION", "BLOCKED"),
    "DELETE_RECORD": ("REMEDIATION", "ABSENT"),
    "REDACT_RECORD": ("REMEDIATION", "REDACTED"),
    "ANONYMIZE_RECORD": ("REMEDIATION", "ANONYMIZED"),
    "VERIFY_RECORD_ABSENT": ("VERIFICATION", "ABSENT"),
    "VERIFY_RECORD_PRESENT": ("VERIFICATION", "PRESENT"),
    "VERIFY_RECORD_REDACTED": ("VERIFICATION", "REDACTED"),
    "VERIFY_RECORD_ANONYMIZED": ("VERIFICATION", "ANONYMIZED"),
    "VERIFY_DATA_FLOW_DISABLED": ("VERIFICATION", "DISABLED"),
    "VERIFY_RESTORE_BLOCKED": ("VERIFICATION", "BLOCKED"),
}
PHASES = ("FINDING", "REMEDIATION", "VERIFICATION")
STATUSES = ("COMPLETE", "INCOMPLETE", "NOT_APPLICABLE")
_OP_RANK = {op: i for i, op in enumerate(OPERATIONS)}
STEP_KEYS = ("step_no", "phase", "system_id", "resource_id", "operation", "state", "evidence_id")


@dataclass(frozen=True)
class Step:
    system_id: str
    resource_id: str
    operation: str
    evidence_id: str = ""

    @property
    def phase(self) -> str:
        return OPERATIONS[self.operation][0]

    @property
    def state(self) -> str:
        return OPERATIONS[self.operation][1]

    def sort_key(self) -> tuple[int, str, str]:
        return (_OP_RANK[self.operation], self.system_id, self.resource_id)


def order_steps(steps: list[Step]) -> list[dict[str, object]]:
    """Dedupe, sort by phase/operation/system/resource, and number from 1."""
    unique: dict[tuple[str, str, str], Step] = {}
    for step in steps:
        if step.operation not in OPERATIONS:
            raise ValueError(f"unknown operation {step.operation!r}")
        unique.setdefault((step.operation, step.system_id, step.resource_id), step)
    ordered = sorted(unique.values(), key=Step.sort_key)
    return [
        {
            "step_no": index,
            "phase": step.phase,
            "system_id": step.system_id,
            "resource_id": step.resource_id,
            "operation": step.operation,
            "state": step.state,
            "evidence_id": step.evidence_id,
        }
        for index, step in enumerate(ordered, start=1)
    ]


def validate_row(status: str, steps: list[dict[str, object]]) -> list[str]:
    """Return contract violations for one output row (empty list when valid)."""
    problems: list[str] = []
    if status not in STATUSES:
        problems.append(f"bad status {status}")
    if status == "NOT_APPLICABLE" and steps:
        problems.append("NOT_APPLICABLE must have []")
    if status != "NOT_APPLICABLE" and not steps:
        problems.append(f"{status} has no steps")
    last_phase = 0
    for index, step in enumerate(steps, start=1):
        if set(step) != set(STEP_KEYS):
            problems.append(f"step {index} keys {sorted(step)}")
            continue
        if step["step_no"] != index:
            problems.append(f"step {index} numbered {step['step_no']}")
        phase, state = OPERATIONS.get(str(step["operation"]), (None, None))
        if phase != step["phase"] or state != step["state"]:
            problems.append(f"step {index} operation/phase/state mismatch")
        rank = PHASES.index(str(step["phase"])) if step["phase"] in PHASES else -1
        if rank < last_phase:
            problems.append(f"step {index} phase out of order")
        last_phase = max(last_phase, rank)
        if status == "COMPLETE" and step["phase"] != "VERIFICATION":
            problems.append(f"step {index} non-verification in COMPLETE")
        if status == "COMPLETE" and not step["evidence_id"]:
            problems.append(f"step {index} COMPLETE verification lacks evidence")
        if status == "INCOMPLETE" and step["phase"] != "FINDING" and step["evidence_id"]:
            problems.append(f"step {index} future step cites evidence")
        if step["phase"] == "FINDING" and not step["evidence_id"]:
            problems.append(f"step {index} finding lacks evidence")
    return problems


def write_output(rows: dict[str, tuple[str, list[dict[str, object]]]], path: Path) -> None:
    """Write case_id,deletion_status,steps_json sorted by case_id (natural numeric order)."""

    def case_key(case_id: str) -> tuple[int, str]:
        tail = case_id.rsplit("_", 1)[-1]
        return (int(tail), case_id) if tail.isdigit() else (10**9, case_id)

    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case_id", "deletion_status", "steps_json"])
        for case_id in sorted(rows, key=case_key):
            status, steps = rows[case_id]
            writer.writerow([case_id, status, json.dumps(steps, ensure_ascii=False, separators=(",", ":"))])


def read_output(path: Path) -> dict[str, tuple[str, list[dict[str, object]]]]:
    with open(path, encoding="utf-8", newline="") as handle:
        return {
            row["case_id"]: (row["deletion_status"], json.loads(row["steps_json"]))
            for row in csv.DictReader(handle)
        }
