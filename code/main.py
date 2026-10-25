"""Run the zero-LLM deterministic deletion audit."""
from __future__ import annotations

import argparse
from pathlib import Path

from common.dataset import load_requests
from common.paths import OUTPUT_CSV
from common.steps import validate_row, write_output
from rules_engine import audit, build_observations, keyword_intent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true", help="run the 32 public sample requests")
    parser.add_argument("--out", type=Path, default=OUTPUT_CSV, help="output CSV path")
    args = parser.parse_args()
    observations = build_observations()
    rows = {request.case_id: audit(request, observations, keyword_intent) for request in load_requests(args.sample)}
    invalid = {case_id: validate_row(status, steps) for case_id, (status, steps) in rows.items() if validate_row(status, steps)}
    if invalid:
        raise ValueError(f"invalid output rows: {invalid}")
    write_output(rows, args.out)


if __name__ == "__main__":
    main()
