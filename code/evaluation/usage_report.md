# Usage report — final full run

The final full-dataset command was:

```bash
python3 code/main.py
```

Approach A is fully deterministic and performs **zero LLM calls**. It does not import or invoke `common.llm`, a hosted API, or a local language model.

| Provider/model | Calls | Input tokens | Output tokens | Total tokens | Estimated cost |
|---|---:|---:|---:|---:|---:|
| None (deterministic Python rules engine) | 0 | 0 | 0 | 0 | $0.00 |
| **Overall** | **0** | **0** | **0** | **0** | **$0.00** |

For 518 requests: average input tokens/request = 0, average output tokens/request = 0, and average estimated cost/request = $0.00.

Dependencies used by the final run are Python 3 standard library and the local `pdftotext` executable for PDF text extraction; neither is an LLM service.
