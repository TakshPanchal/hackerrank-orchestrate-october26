"""Contract tests for the LLM response boundary."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.main import canonicalize_repaired_response, normalize_response


class NormalizeResponseTests(unittest.TestCase):
    def test_orders_and_numbers_a_complete_response(self) -> None:
        status, steps, violations = normalize_response({
            "status": "COMPLETE",
            "steps": [
                {
                    "system_id": "account_service",
                    "resource_id": "account_005",
                    "operation": "VERIFY_RECORD_ABSENT",
                    "evidence_id": "evidence_54",
                },
            ],
        })

        self.assertEqual("COMPLETE", status)
        self.assertEqual([], violations)
        self.assertEqual(1, steps[0]["step_no"])
        self.assertEqual("VERIFICATION", steps[0]["phase"])

    def test_reports_a_remediation_evidence_contract_violation(self) -> None:
        _, _, violations = normalize_response({
            "status": "INCOMPLETE",
            "steps": [
                {
                    "system_id": "account_service",
                    "resource_id": "account_005",
                    "operation": "REPORT_REMAINING_RECORD",
                    "evidence_id": "evidence_54",
                },
                {
                    "system_id": "account_service",
                    "resource_id": "account_005",
                    "operation": "DELETE_RECORD",
                    "evidence_id": "evidence_54",
                },
            ],
        })

        self.assertEqual(["step 2 future step cites evidence"], violations)


    def test_canonicalizes_required_empty_future_evidence_after_repair(self) -> None:
        status, steps, violations = canonicalize_repaired_response({
            "status": "INCOMPLETE",
            "steps": [
                {
                    "system_id": "account_service",
                    "resource_id": "account_005",
                    "operation": "REPORT_REMAINING_RECORD",
                    "evidence_id": "evidence_54",
                },
                {
                    "system_id": "account_service",
                    "resource_id": "account_005",
                    "operation": "DELETE_RECORD",
                    "evidence_id": "evidence_54",
                },
            ],
        })

        self.assertEqual("INCOMPLETE", status)
        self.assertEqual([], violations)
        self.assertEqual("", steps[1]["evidence_id"])


if __name__ == "__main__":
    unittest.main()
