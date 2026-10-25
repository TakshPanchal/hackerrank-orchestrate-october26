"""Tests that cached LLM results remain free in a fresh usage ledger."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from llm import ClaudeCLI


class ClaudeCLICacheTests(unittest.TestCase):
    def test_cached_result_records_zero_cost(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ledger = root / "usage.jsonl"
            cache = root / "cache"
            cache.mkdir()
            request = {
                "prompt": "case", "system": "system", "model": "haiku", "schema": None,
                "tools": None, "allowed_tools": None,
            }
            key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
            (cache / f"{key}.json").write_text(json.dumps({
                "text": "cached", "structured": {},
                "usage": [{"model": "haiku", "input_tokens": 10, "output_tokens": 2, "cost_usd": 1.25}],
                "num_turns": 1,
            }), encoding="utf-8")

            ClaudeCLI(ledger, cache).complete("case", system="system")

            row = json.loads(ledger.read_text(encoding="utf-8"))
            self.assertTrue(row["cached"])
            self.assertEqual(0.0, row["cost_usd"])
            self.assertEqual(0, row["input_tokens"])
            self.assertEqual(0, row["output_tokens"])


if __name__ == "__main__":
    unittest.main()
