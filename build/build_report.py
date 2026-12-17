"""Build the CSAT economics benchmark report (docs/index.html).

Usage:
    python build/build_report.py --data-dir "<folder with the two xlsx files>"

Inputs (not committed to this repository):
    benchmark_all_models_overall_final.xlsx  - cross-generator variant benchmark
    benchmark_all_models_2027_CSAT.xlsx      - 2027 CSAT (LaTeX conversion only)

Only aggregated numbers and item metadata are written to the page.
Item text, model responses and changed-context notes are never exported.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).resolve().parent / "template.html"
OUT = ROOT / "docs" / "index.html"

MAIN_FILE = "benchmark_all_models_overall_final.xlsx"
CSAT_FILE = "benchmark_all_models_2027_CSAT.xlsx"

# Columns that must never reach the published page.
PRIVATE_COLS = ("content_TEX", "bench_response_text", "changed_context",
                "bench_usage_json", "bench_price_json", "bench_policy_json",
                "bench_response_id", "bench_error")

PROVIDERS = {
    "OpenAI": {"logo": "logos/openai.svg", "color": "#10A37F"},
    "Claude": {"logo": "logos/anthropic.svg", "color": "#D97757"},
    "Gemini": {"logo": "logos/google.svg", "color": "#4285F4"},
    "Grok": {"logo": "logos/xai.svg", "color": "#5B5B5B"},
    "Upstage": {"logo": "logos/solar.svg", "color": "#8E5CF0"},
}
FRONTIER = ["Claude", "Gemini", "OpenAI", "Grok"]  # the four generator models

CATEGORY_EN = {
    "일반경제": "General Economics",
    "미시경제": "Microeconomics",
    "거시경제": "Macroeconomics",
    "국제경제": "International Economics",
    "금융": "Finance",
}
REASONING_EN = {
    "개념적 추론": "Conceptual reasoning",
    "수치 계산": "Numerical calculation",
    "비교정태 분석": "Comparative statics",
    "해석": "Interpretation",
}
METHOD_EN = {
    "method1": "Method 1: context change",
    "method2": "Method 2: answer-based reverse generation",
}


def load(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path, sheet_name="default",
                       usecols=lambda c: c not in PRIVATE_COLS)
    df["범주"] = df["범주"].astype(str).str.strip()
    df["image"] = df["그림"].fillna(0).astype(float).eq(1).map({True: "Image", False: "No image"})
    df["ok"] = df["bench_correct"].eq(True)
    df["status"] = df["bench_status"].astype(str)
    return df


def aggregate(g: pd.DataFrame) -> dict:
    """Paper Table 1 / A1 formulas (see methodology section of the report)."""
    selected = len(g)
    correct = int(g["ok"].sum())
    timeout = int(g["status"].eq("timeout").sum())
    invalid = int(g["status"].eq("invalid_answer").sum())
    timed = g[~g["status"].eq("timeout")]
    total_sec = float(timed["bench_elapsed_seconds"].sum())
    correct_timed = int(timed["ok"].sum())
    cost = float(g["bench_known_cost_usd"].sum())
    return {
        "items": selected,
        "correct": correct,
        "timeout": timeout,
        "invalid": invalid,
        "error_rate": (timeout + invalid) / selected,
        "pass1": correct / selected,
        "valid_pass1": correct / (selected - timeout) if selected > timeout else None,
        "cost": cost,
        "cost_per_100": cost / selected * 100,
        "total_sec": total_sec,
        "mean_sec": total_sec / len(timed) if len(timed) else None,
        "cost_eff": correct / cost * 0.001 if cost else None,
        "speed_eff": correct_timed / total_sec if total_sec else None,
        "unknown_cost_rows": int((~g["bench_cost_complete"].eq(True)).sum()),
    }


def check_against_sheets(df: pd.DataFrame, path: Path) -> None:
    """Fail the build if our numbers drift from the collaborator's summary sheets."""
    overall = pd.read_excel(path, sheet_name="overall_summary").set_index("provider")
    summary = pd.read_excel(path, sheet_name="summary").set_index(["input_file", "provider"])
    pairs = [("items", "selected_rows"), ("correct", "correct_rows"),
             ("timeout", "excluded_timeout_rows"), ("invalid", "invalid_response_rows"),
             ("total_sec", "total_seconds"), ("cost", "known_cost_usd")]
    for prov, g in df.groupby("bench_provider"):
        a = aggregate(g)
        for mine, theirs in pairs:
            assert math.isclose(a[mine], overall.loc[prov, theirs], abs_tol=1e-6), (prov, mine)
    for (f, prov), g in df.groupby(["bench_input_file", "bench_provider"]):
        a = aggregate(g)
        for mine, theirs in pairs:
            assert math.isclose(a[mine], summary.loc[(f, prov), theirs], abs_tol=1e-6), (f, prov, mine)


def breakdown(df: pd.DataFrame, col: str, order: list[str], labels: dict | None = None) -> dict:
    out = {"levels": [(labels or {}).get(l, l) for l in order], "solvers": {}}
    for prov in PROVIDERS:
        g = df[df["bench_provider"] == prov]
        accs, ns = [], []
        for lvl in order:
            s = g[g[col] == lvl]
            ns.append(int(len(s)))
            accs.append(float(s["ok"].mean()) if len(s) else None)
        out["solvers"][prov] = {"acc": accs, "n": ns}
    return out


def r(x, nd=6):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), nd)


def build(data_dir: Path) -> dict:
    main_path = data_dir / MAIN_FILE
    df = load(main_path)
    check_against_sheets(df, main_path)

    df["generator"] = df["bench_generator"].astype(str)
    df["solver"] = df["bench_provider"].astype(str)
    orig = df["original_prob_id"].astype(str).str.extract(r"^([A-Z0-9]+)-(\d{4})")
    df["exam"], df["year"] = orig[0], orig[1]

    items = df.drop_duplicates("prob_id")
    model_names = df.groupby("solver")["bench_requested_model"].first().to_dict()

    # --- Leaderboard (Table 1) ---
    solvers = []
    for prov, g in df.groupby("solver"):
        a = aggregate(g)
        a.update({
            "provider": prov,
            "model": model_names[prov],
            "logo": PROVIDERS[prov]["logo"],
            "color": PROVIDERS[prov]["color"],
            "generators": sorted(g["generator"].unique().tolist()),
            "out_tokens": float(g["bench_output_tokens"].mean()),
            "reasoning_tokens": float(g["bench_reasoning_tokens"].fillna(0).mean()),
            "input_tokens": float(g["bench_input_tokens"].mean()),
        })
        solvers.append(a)
    solvers.sort(key=lambda s: -s["pass1"])

    # --- Generator x solver (Table A1) ---
    cross = []
    for (gen, prov), g in df.groupby(["generator", "solver"]):
        a = aggregate(g)
        cross.append({"generator": gen, "solver": prov, **{k: a[k] for k in
                      ("items", "correct", "pass1", "valid_pass1", "error_rate", "timeout", "invalid")}})
    gen_items = items.groupby("generator").size().to_dict()
    gen_method = items.groupby(["generator", "prompt_method"]).size().unstack(fill_value=0)

    # --- Breakdowns ---
    cat_order = [c for c in CATEGORY_EN if c in set(df["범주"])]
    rsn_order = [c for c in REASONING_EN if c in set(df["economic_reasoning"])]
    breakdowns = {
        "method": {"title": "Variant method", **breakdown(df, "prompt_method", ["method1", "method2"], METHOD_EN)},
        "point": {"title": "Point value", **breakdown(df, "prob_point", [2, 3], {2: "2 pt", 3: "3 pt"})},
        "image": {"title": "Figure / table", **breakdown(df, "image", ["No image", "Image"])},
        "category": {"title": "Category", **breakdown(df, "범주", cat_order, CATEGORY_EN)},
        "reasoning": {"title": "Reasoning type", **breakdown(df, "economic_reasoning", rsn_order, REASONING_EN)},
        "exam": {"title": "Source exam", **breakdown(df, "exam", ["CSAT", "MCSAT6", "MCSAT9"])},
        "year": {"title": "Source year", **breakdown(df, "year", sorted(df["year"].dropna().unique()))},
    }
    composition = {k: {"levels": v["levels"],
                       "items": [int((items[col] == lvl).sum()) for lvl in order]}
                   for k, (v, col, order) in {
                       "method": (breakdowns["method"], "prompt_method", ["method1", "method2"]),
                       "point": (breakdowns["point"], "prob_point", [2, 3]),
                       "image": (breakdowns["image"], "image", ["No image", "Image"]),
                       "category": (breakdowns["category"], "범주", cat_order),
                       "reasoning": (breakdowns["reasoning"], "economic_reasoning", rsn_order),
                       "exam": (breakdowns["exam"], "exam", ["CSAT", "MCSAT6", "MCSAT9"]),
                       "year": (breakdowns["year"], "year", sorted(df["year"].dropna().unique())),
                   }.items()}

    # --- Similarity ---
    edges = [0, 0.2, 0.4, 0.6, 0.8, 1.0]
    labels = ["0.0–0.2", "0.2–0.4", "0.4–0.6", "0.6–0.8", "0.8–1.0"]
    df["sim_bin"] = pd.cut(df["similarity"], edges, labels=labels, include_lowest=True)
    items_sim = items.assign(sim_bin=pd.cut(items["similarity"], edges, labels=labels, include_lowest=True))
    sim = {"bins": labels,
           "items": {m: [int(((items_sim["prompt_method"] == m) & (items_sim["sim_bin"] == b)).sum()) for b in labels]
                     for m in ["method1", "method2"]},
           "solvers": {}}
    for prov in PROVIDERS:
        g = df[df["solver"] == prov]
        sim["solvers"][prov] = {
            "acc": [r(g[g["sim_bin"] == b]["ok"].mean()) if (g["sim_bin"] == b).any() else None for b in labels],
            "n": [int((g["sim_bin"] == b).sum()) for b in labels]}
    sim["mean_by_method"] = {m: r(items[items["prompt_method"] == m]["similarity"].mean(), 3)
                             for m in ["method1", "method2"]}

    # --- Failures ---
    wrong = df[~df["ok"]]
    per_item = wrong.groupby("prob_id")
    miss_count = per_item.size()
    frontier_wrong = wrong[wrong["solver"].isin(FRONTIER)]
    fail_items = []
    for pid, g in frontier_wrong.groupby("prob_id"):
        row = items[items["prob_id"] == pid].iloc[0]
        all_wrong = wrong[wrong["prob_id"] == pid]
        fail_items.append({
            "prob_id": pid,
            "original": str(row["original_prob_id"]),
            "generator": row["generator"],
            "method": str(row["prompt_method"]),
            "category": CATEGORY_EN.get(row["범주"], row["범주"]),
            "reasoning": REASONING_EN.get(row["economic_reasoning"], row["economic_reasoning"]),
            "point": int(row["prob_point"]),
            "image": row["image"],
            "missed_by": [{"solver": s, "status": st} for s, st in
                          zip(all_wrong["solver"], all_wrong["status"])],
        })
    fail_items.sort(key=lambda x: (-len(x["missed_by"]), x["prob_id"]))
    n_solvers_per_item = df.groupby("prob_id")["solver"].nunique()
    dist = (miss_count.reindex(items["prob_id"], fill_value=0)).value_counts().sort_index()
    failures = {
        "status_by_solver": {prov: {"incorrect": int(((g["status"] == "ok") & ~g["ok"]).sum()),
                                    "invalid": int(g["status"].eq("invalid_answer").sum()),
                                    "timeout": int(g["status"].eq("timeout").sum())}
                             for prov, g in df.groupby("solver")},
        "miss_distribution": {int(k): int(v) for k, v in dist.items()},
        "all_correct_items": int((miss_count.reindex(items["prob_id"], fill_value=0) == 0).sum()),
        "frontier_items": fail_items,
        "solvers_per_item": int(n_solvers_per_item.mode()[0]),
    }

    # --- 2027 CSAT ---
    csat = load(data_dir / CSAT_FILE)
    csat_items = csat.drop_duplicates("prob_id")
    csat_rows = []
    for prov, g in csat.groupby("bench_provider"):
        a = aggregate(g)
        csat_rows.append({"provider": prov, "model": g["bench_requested_model"].iloc[0],
                          "logo": PROVIDERS[prov]["logo"], "color": PROVIDERS[prov]["color"],
                          **{k: a[k] for k in ("items", "correct", "pass1", "mean_sec", "cost", "timeout", "invalid")}})
    csat_rows.sort(key=lambda x: [s["provider"] for s in solvers].index(x["provider"]))
    csat2027 = {
        "items": int(len(csat_items)),
        "rows": csat_rows,
        "composition": {
            "Category": {CATEGORY_EN.get(k, k): int(v) for k, v in csat_items["범주"].value_counts().items()},
            "Point value": {f"{k} pt": int(v) for k, v in csat_items["prob_point"].value_counts().sort_index().items()},
            "Figure / table": {k: int(v) for k, v in csat_items["image"].value_counts().items()},
            "Reasoning type": {REASONING_EN.get(k, k): int(v) for k, v in
                               csat_items["economic_reasoning"].value_counts().items()},
        },
        "in_variant_pool": bool(((df["exam"] == "CSAT") & (df["year"] == "2027")).any()),
    }

    meta = {
        "rows": int(len(df)),
        "items": int(len(items)),
        "originals": int(items["original_prob_id"].nunique()),
        "solvers": len(solvers),
        "generators": len(gen_items),
        "methods": {m: int((items["prompt_method"] == m).sum()) for m in ["method1", "method2"]},
        "human_pass": int(items["human_judge"].astype(str).eq("T").sum()),
        "llm_pass": int(items["llm_judge"].eq(True).sum()),
        "numbers_match_m1": int(items.loc[items["prompt_method"] == "method1", "numbers_match"].eq(1).sum()),
        "similarity_mean": r(items["similarity"].mean(), 3),
        "similarity_min": r(items["similarity"].min(), 3),
        "similarity_max": r(items["similarity"].max(), 3),
        "original_exam_year": pd.crosstab(items.drop_duplicates("original_prob_id")["exam"],
                                          items.drop_duplicates("original_prob_id")["year"]).to_dict(),
        "built": date.today().isoformat(),
    }

    return {
        "meta": meta,
        "solvers": solvers,
        "cross": cross,
        "gen_items": {k: int(v) for k, v in gen_items.items()},
        "gen_method": {g: {m: int(gen_method.loc[g, m]) for m in gen_method.columns} for g in gen_method.index},
        "breakdowns": breakdowns,
        "composition": composition,
        "similarity": sim,
        "failures": failures,
        "csat2027": csat2027,
        "providers": PROVIDERS,
        "frontier": FRONTIER,
    }


def clean(o):
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [clean(v) for v in o]
    if isinstance(o, float):
        return None if math.isnan(o) else round(o, 6)
    if hasattr(o, "item"):
        return clean(o.item())
    return o


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", required=True, type=Path)
    args = ap.parse_args()
    data = clean(build(args.data_dir))
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", payload)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
