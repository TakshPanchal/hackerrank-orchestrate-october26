"""Small runnable behavioral cases for the deterministic policy engine."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.dataset import Request
from common.observations import Observation
from rules_engine.engine import _operations
from rules_engine.intent import keyword_intent
from rules_engine.engine import ResourceState


def request(text: str) -> Request:
    return Request("custom", "nobody@example.invalid", "2026-01-01T00:00:00Z", "NOT_STARTED", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", text)


def state(category: str, value: str) -> ResourceState:
    observation = Observation("evidence_custom", "2026-01-01T00:00:00Z", "test_service", "test_store", "resource_1", value, category)
    return ResourceState(observation, value, ())


def main() -> None:
    cases = [
        ("multilingual deletion", keyword_intent(request("Solicito la eliminación permanente de mi cuenta.")), True),
        ("negated deletion", keyword_intent(request("Do not delete my account; I only need a password reset.")), False),
        ("unsafe backup", _operations(state("BACKUP_ARCHIVE", "RESTORABLE")), ("REPORT_RESTORE_RISK", "BLOCK_RESTORE", "VERIFY_RESTORE_BLOCKED")),
        ("redacted tombstone", _operations(state("ACCOUNT_TOMBSTONE", "REDACTED")), (None, None, "VERIFY_RECORD_REDACTED")),
    ]
    for name, actual, expected in cases:
        assert actual == expected, f"{name}: expected {expected!r}, got {actual!r}"
    print(f"{len(cases)} custom cases passed")


if __name__ == "__main__":
    main()
