# Deterministic rules engine (Approach A)

This implementation makes **zero LLM calls**. It resolves the request subject from current and historical identity data, normalizes participant-visible evidence into `Observation` objects, retains physical store identity for replica analysis, links records through identifiers and traces, reconstructs the point-in-time state, and applies the deletion policy.

## Architecture

- `rules_engine.parsers` reads SQLite tables, JSON bundles/configuration/ledger exports, key-value and JSON-line logs, trace start/completion pairs, handover text, PDF text (`pdftotext`), and `system_activity.csv`.
- `rules_engine.engine` links observations to every historical identifier, resolves deletion-worker primary-account candidates through evidence, workflow timing, and participant-visible results, evaluates latest state per `(resource, physical store)`, prevents a clean primary from masking a replica, and produces ordered policy steps.
- `rules_engine.intent` implements a multilingual, negation-aware keyword classifier.

PNG screenshots are deliberately skipped. No dependable bundled local OCR is available and no image text is hand-transcribed; this is a known evidence gap.

## Stable public API

```python
rules_engine.build_observations(extra: list[Observation] = ()) -> list[Observation]
rules_engine.audit(request, observations, intent: IntentClassifier) -> tuple[str, list[dict]]
rules_engine.intent.keyword_intent: IntentClassifier
```

`rules_engine.diagnostics(case_id)` returns linked resource IDs, unresolved links, unresolved primary-account candidate lists, resolved primary account, and conflicting physical stores from the latest audit.

## Run

Requirements: Python 3 standard library and `pdftotext` (Poppler) for PDF evidence. No network access, API key, model, or third-party Python package is required.

```bash
python3 code/main.py
python3 code/main.py --sample --out sample_predictions.csv
python3 code/evaluation/score.py --pred sample_predictions.csv
python3 code/evaluation/custom_cases.py
```

The first command writes the 518-row `output.csv` at the repository root. The entry point validates every row with `common.steps.validate_row` before writing.
