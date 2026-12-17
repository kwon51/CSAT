# CSAT Economics LLM Benchmark

Can LLMs solve Korean CSAT (수능) economics problems they have never seen?

Four frontier models rewrite past CSAT and mock-exam economics items into 2,253 new variants. Every model is then scored only on variants written by *other* models (cross-generator design). A separate check runs the 2027 CSAT itself.

## 📊 View the report

**➡️ [https://kwon51.github.io/CSAT/](https://kwon51.github.io/CSAT/)**

## Rebuilding the report

The page is generated from item-level evaluation results, which are not stored in this repository.

```bash
pip install -r requirements.txt
python build/build_report.py --data-dir "<folder with the evaluation xlsx files>"
```

The script recomputes the paper's Table 1 and Table A1 from item-level rows, checks them against the evaluation summary sheets, and writes `docs/index.html`. Only aggregated numbers and item metadata are published. Item text and model responses are not.
