# Tool-using deletion-audit agent

This solution assigns one independent Claude CLI investigation to each deletion request. The model receives the request, the resolved subject and every current/historical identifier (including derived historical email hashes), policy table, operation table, audit cutoff, and evidence manifest. It then uses read-only `Read`, `Grep`, `Glob`, and narrowly allowlisted `sqlite3`/`pdftotext` Bash tools to inspect the participant-visible dataset.

The system prompt requires the model—not deterministic code—to decide deletion intent, linked resources, physical-store state, policy treatment, citation, and final status. It explicitly covers claim-versus-proof, the evidence-time cutoff, replica drift, and citation requirements. The harness only converts the structured model response to canonical step ordering, validates the output contract, and makes one repair call with the contract violations if necessary.

## Requirements

- Python 3 standard library
- `claude` CLI authenticated for `claude -p`
- `pdftotext` (Poppler) for PDF evidence
- `sqlite3` CLI is optional but available to the Claude investigator when installed

Run commands from the repository root.

## Commands

```bash
# Public calibration sample, one model at a time
python3 code/main.py --sample --model haiku --out sample_predictions_haiku.csv --workers 6
python3 code/evaluation/score.py --pred sample_predictions_haiku.csv --details

# Try Sonnet after a weak Haiku result
python3 code/main.py --sample --model sonnet --out sample_predictions_sonnet.csv --workers 6
python3 code/evaluation/score.py --pred sample_predictions_sonnet.csv --details

# Full workflow: calibrates Haiku, tries Sonnet only when Haiku target F1 is below
# 80%, projects the selected model's 518-case cost, and runs full evaluation only
# when the projection is no more than USD 25.
python3 code/main.py --workers 6
```

`--out PATH`, `--model {haiku,sonnet}`, `--workers N`, and `--max-budget-usd USD` are available for controlled runs. The default per-case budget is USD 0.20. Sample CSVs are emitted at the repository root; a permitted full run writes `output.csv` there.

## Determinism, caching, and cost gate

Responses are cached under `code/agent/cache/` by the complete model request, so repeated case investigations are deterministic and do not call the model again. Usage ledgers are kept under `code/agent/ledger/`; `code/evaluation/usage_report.md` is generated from the fresh ledger for the latest sample or full run using `summarize_ledger`.

The default full command is deliberately gated. It records measured sample costs, multiplies the selected model's 32-case sample cost by `518 / 32`, and exits without full evaluation when that projection exceeds USD 25. In that case the sample predictions, ledgers, report, and code remain available for review.
