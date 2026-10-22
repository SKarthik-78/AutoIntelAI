"""tools/make_results_table.py - turn evaluation_results.csv into the tables for the project report.

Step 1 (creates evaluation_results.csv):
    python evaluate_model.py dataset\\vehicle_dataset.csv --test-size 0.2 --seed 42
Step 2 (this tool):
    python tools\\make_results_table.py
Output: report_results_tables.md  (readable tables)  and  report_results_classes.csv / report_results_confusion.csv
(open them in Excel and copy into Word, or use Insert > Table > Convert Text to Table).

Everything is computed from the real file - no number is typed in by hand.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

import pandas as pd

ORDER = ["Low", "Medium", "High"]


def _md(df: pd.DataFrame, index: bool = False) -> str:
    frame = df.reset_index() if index else df
    cols = [str(c) for c in frame.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for _, row in frame.iterrows():
        lines.append("| " + " | ".join(str(v) for v in row.tolist()) + " |")
    return "\n".join(lines)


def build_tables(res: pd.DataFrame):
    """(per-class table, confusion matrix, overall dict) from a frame with true_risk and pred_risk columns."""
    if not {"true_risk", "pred_risk"} <= set(res.columns):
        raise ValueError("the file needs the columns true_risk and pred_risk (it is made by evaluate_model.py).")
    res = res.dropna(subset=["true_risk", "pred_risk"]).copy()
    if res.empty:
        raise ValueError("the file has no rows to evaluate.")
    res["true_risk"] = res["true_risk"].astype(str).str.strip().str.title()
    res["pred_risk"] = res["pred_risk"].astype(str).str.strip().str.title()
    seen = set(res["true_risk"]) | set(res["pred_risk"])
    labels: List[str] = [c for c in ORDER if c in seen] + sorted(seen - set(ORDER))
    cm = pd.crosstab(res["true_risk"], res["pred_risk"]).reindex(index=labels, columns=labels, fill_value=0)
    cm.index.name, cm.columns.name = "Actual \\ Predicted", None
    rows = []
    for c in labels:
        tp = int(cm.loc[c, c])
        pred, actual = int(cm[c].sum()), int(cm.loc[c].sum())
        p = tp / pred if pred else 0.0
        r = tp / actual if actual else 0.0
        f = 2 * p * r / (p + r) if (p + r) else 0.0
        rows.append({"Class": c, "Precision": round(p, 3), "Recall": round(r, 3), "F1-score": round(f, 3), "Support": actual})
    per = pd.DataFrame(rows)
    total = len(res)
    correct = int((res["true_risk"] == res["pred_risk"]).sum())
    overall = {"rows": total, "accuracy": round(correct / total, 4),
               "macro_f1": round(float(per["F1-score"].mean()), 3),
               "weighted_f1": round(float((per["F1-score"] * per["Support"]).sum() / per["Support"].sum()), 3)}
    if "model" in res.columns:
        overall["model_used"] = ", ".join(sorted(map(str, res["model"].dropna().unique())))
    return per, cm, overall


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default="evaluation_results.csv")
    ap.add_argument("--outdir", default=".")
    a = ap.parse_args(argv)
    src = Path(a.input)
    if not src.exists():
        print(f"{src} not found. Run first:  python evaluate_model.py dataset\\vehicle_dataset.csv --test-size 0.2 --seed 42")
        return 1
    try:
        per, cm, overall = build_tables(pd.read_csv(src))
    except ValueError as exc:
        print(f"Cannot build the tables: {exc}")
        return 1
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    per.to_csv(out / "report_results_classes.csv", index=False)
    cm.to_csv(out / "report_results_confusion.csv")
    text = (f"# Classifier results\n\nRows evaluated: {overall['rows']}  \nAccuracy: {overall['accuracy']:.2%}  \n"
            f"Macro F1: {overall['macro_f1']}  \nWeighted F1: {overall['weighted_f1']}  \n"
            + (f"Model used: {overall['model_used']}  \n" if "model_used" in overall else "")
            + "\n## Per-class precision, recall and F1\n\n" + _md(per)
            + "\n\n## Confusion matrix (rows = actual, columns = predicted)\n\n" + _md(cm, index=True) + "\n")
    (out / "report_results_tables.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Saved: {out / 'report_results_tables.md'}, report_results_classes.csv, report_results_confusion.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
