# LLM Usage Report

Cost-gate sample calibration. Sonnet was selected by public target F1 (86.7% versus Haiku 70.1%).

| Model | Sample cost (USD) | Cost / case (USD) | Projected 518-case cost (USD) |
|---|---:|---:|---:|
| claude-haiku-5-5 | 0.4337 | 0.01355 | 7.0204 |
| claude-sonnet-5-5 | 7.0284 | 0.21964 | 113.7716 |

The hard USD 25 gate selected Sonnet for quality but blocked the full 518-case run because its projection is USD 113.7716. The table below is `summarize_ledger` over the fresh combined sample ledger.

| Model | Calls | Served from cache | Input tokens | Output tokens | Total tokens | Avg tokens / request | Cost (USD) | Cost / request (USD) |
|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 70 | 35 | 8,506,962 | 268,966 | 8,775,928 | 274,247.8 | 0.4337 | 0.01355 |
| claude-sonnet-5-5 | 178 | 39 | 12,118,196 | 128,514 | 12,246,710 | 382,709.7 | 7.0284 | 0.21964 |
| **Overall** | 248 | 74 | 20,625,158 | 397,480 | 21,022,638 | 656,957.4 | 7.4621 | 0.23319 |

Projected 518-case model cost from this 32-case sample: **$113.7716**.
