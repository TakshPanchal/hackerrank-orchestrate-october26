"""Runnable contract cases supplementing the public sample evaluation.

Run with: python3 code/evaluation/custom_cases.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.main import normalize_response


CASES = [
    (
        "non-deletion request is empty",
        {"status": "NOT_APPLICABLE", "steps": []},
        "NOT_APPLICABLE",
        [],
    ),
    (
        "completed deletion cites a verification proof",
        {
            "status": "COMPLETE",
            "steps": [{
                "system_id": "account_service",
                "resource_id": "account_999",
                "operation": "VERIFY_RECORD_ABSENT",
                "evidence_id": "evidence_99",
            }],
        },
        "COMPLETE",
        [],
    ),
    (
        "incomplete flow is ordered before record remediation",
        {
            "status": "INCOMPLETE",
            "steps": [
                {
                    "system_id": "account_service",
                    "resource_id": "account_999",
                    "operation": "DELETE_RECORD",
                    "evidence_id": "",
                },
                {
                    "system_id": "sync_service",
                    "resource_id": "flow_999",
                    "operation": "REPORT_ACTIVE_DATA_FLOW",
                    "evidence_id": "activity_999",
                },
                {
                    "system_id": "sync_service",
                    "resource_id": "flow_999",
                    "operation": "DISABLE_DATA_FLOW",
                    "evidence_id": "",
                },
            ],
        },
        "INCOMPLETE",
        [],
    ),
]


def main() -> None:
    for name, response, expected_status, expected_violations in CASES:
        status, steps, violations = normalize_response(response)
        assert status == expected_status, (name, status)
        assert violations == expected_violations, (name, violations)
        if name == "incomplete flow is ordered before record remediation":
            assert [step["operation"] for step in steps] == [
                "REPORT_ACTIVE_DATA_FLOW", "DISABLE_DATA_FLOW", "DELETE_RECORD"
            ]
        print(f"PASS: {name}")


if __name__ == "__main__":
    main()
