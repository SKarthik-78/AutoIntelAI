"""tests/test_results_table.py - the report-table helper computes the same numbers as scikit-learn."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import make_results_table as mrt  # noqa: E402

ROWS = ([("Low", "Low")] * 8 + [("Low", "Medium")] * 2 + [("Medium", "Medium")] * 5 + [("Medium", "High")] * 3
        + [("High", "High")] * 6 + [("High", "Medium")] * 1)


def _frame():
    return pd.DataFrame(ROWS, columns=["true_risk", "pred_risk"])


def test_numbers_match_scikit_learn():
    from sklearn.metrics import accuracy_score, precision_recall_fscore_support
    res = _frame()
    per, cm, overall = mrt.build_tables(res)
    p, r, f, s = precision_recall_fscore_support(res["true_risk"], res["pred_risk"], labels=["Low", "Medium", "High"], zero_division=0)
    assert list(per["Class"]) == ["Low", "Medium", "High"]
    for got, want in ((per["Precision"], p), (per["Recall"], r), (per["F1-score"], f), (per["Support"], s)):
        assert [round(float(x), 3) for x in got] == [round(float(x), 3) for x in want]
    assert overall["accuracy"] == round(accuracy_score(res["true_risk"], res["pred_risk"]), 4) and overall["rows"] == 25
    assert int(cm.loc["Low", "Medium"]) == 2 and int(cm.values.sum()) == 25


def test_messy_labels_and_missing_classes_do_not_crash():
    res = pd.DataFrame({"true_risk": [" low", "HIGH", None, "Low"], "pred_risk": ["Low", "high ", "Low", "Critical"]})
    per, cm, overall = mrt.build_tables(res)
    assert set(per["Class"]) == {"Low", "High", "Critical"} and overall["rows"] == 3
    assert per.loc[per["Class"] == "Critical", "Precision"].iloc[0] == 0.0           # predicted but never right: 0, not an error


def test_bad_files_give_a_clear_message(tmp_path, capsys):
    with pytest.raises(ValueError):
        mrt.build_tables(pd.DataFrame({"a": [1]}))
    with pytest.raises(ValueError):
        mrt.build_tables(pd.DataFrame({"true_risk": [None], "pred_risk": [None]}))
    assert mrt.main(["--input", str(tmp_path / "missing.csv")]) == 1
    assert "evaluate_model.py" in capsys.readouterr().out


def test_command_writes_the_three_files(tmp_path):
    src = tmp_path / "evaluation_results.csv"
    _frame().assign(model="Random Forest").to_csv(src, index=False)
    assert mrt.main(["--input", str(src), "--outdir", str(tmp_path / "out")]) == 0
    out = tmp_path / "out"
    md = (out / "report_results_tables.md").read_text(encoding="utf-8")
    assert "Accuracy: 76.00%" in md and "Random Forest" in md and "| Class | Precision | Recall | F1-score | Support |" in md
    assert (out / "report_results_classes.csv").exists() and (out / "report_results_confusion.csv").exists()
