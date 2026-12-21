"""Run scikit-learn templates through the same pandas engine as the user."""
import ast
import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import pytest
from sklearn.model_selection import train_test_split

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
from engine import Engine
from ml_tools import recipes


def _render(item, **overrides):
    params = {field["key"]: field["value"] for field in item["params"]}
    assert len(params) == len(item["params"])
    assert params.keys() == set(re.findall(r"\{\{(\w+)\}\}", item["code"]))
    assert overrides.keys() <= params.keys()
    for field in item["params"]:
        if "options" in field:
            choices = {option["value"] for option in field["options"]}
            if field.get("multiple"):
                assert field["selected"] and set(field["selected"]) <= choices
                assert ast.literal_eval(field["value"]) == [ast.literal_eval(v) for v in field["selected"]]
            else:
                assert field["value"] in choices
    params.update(overrides)
    return re.sub(r"\{\{(\w+)\}\}", lambda m: params[m[1]], item["code"])


def _example(engine, uid, **kwargs):
    item = next(x for x in recipes(engine.df, engine.df2) if x["id"] == "ml_" + uid)
    return engine.run(_render(item, **kwargs))


def test_all_ml_buttons_create_reusable_tables():
    engine = Engine()
    engine.df2 = engine.df.head(7).copy()
    raw, second = engine.df.copy(), engine.df2.copy()
    menu = recipes(raw, second)
    json.dumps(menu, allow_nan=False)
    assert len(menu) >= 40 and len({x["id"] for x in menu}) == len(menu)
    assert len({x["group"] for x in menu}) >= 9
    for item in menu:
        assert item["api"].startswith("sklearn.") and item["id"].startswith("ml_")
        assert not item["manual"]
        code = _render(item)
        try:
            out = engine.run(code)
            json.dumps(out, allow_nan=False)
            assert out["canApply"] and out["total"] > 0
            if item["group"] in ("分类模型", "回归模型"):
                if item["id"].startswith("ml_predict"):
                    assert out["total"] == 7
                else:
                    assert 200 < out["total"] < 250
                    assert [c["name"] for c in out["columns"][:2]] == ["真实值", "预测值"]
                    assert "测试集" in out["text"]
                    if item["group"] == "分类模型":
                        assert out["images"] and "准确率" in out["text"]
            if item["group"] in ("聚类分析", "异常检测"):
                assert out["total"] == len(raw) and out["images"]
                assert len(out["columns"]) > raw.shape[1]
        except Exception as exc:
            raise AssertionError(f"{item['id']}\n{code}") from exc
    pd.testing.assert_frame_equal(engine.df, raw)
    pd.testing.assert_frame_equal(engine.df2, second)


def test_held_out_metrics_and_target_exclusion():
    engine = Engine()
    x = np.arange(40, dtype=float)
    engine.df = pd.DataFrame({"x": x, "label": x % 2, "y": 2 * x + 5}, index=x + 100)
    kwargs = dict(features="['x', 'y']", target="'y'", test="0.25", seed="1")
    out = _example(engine, "linear", **kwargs)
    _, test = train_test_split(engine.df, test_size=0.25, random_state=1)
    assert len(out["rows"]) == 10 and out["index"] == test.index.tolist()
    np.testing.assert_allclose(np.array(out["rows"])[:, 1], test["y"])
    assert "MAE" in out["text"] and "RMSE" in out["text"]

    # Target edits in the test set must not influence training or predictions.
    engine.df.loc[test.index, "y"] += 9999
    rerun = _example(engine, "linear", **kwargs)
    np.testing.assert_allclose(np.array(rerun["rows"])[:, 1], test["y"])
    np.testing.assert_allclose(np.array(rerun["rows"])[:, 2], 9999)
    with pytest.raises(ValueError, match="特征"):
        _example(engine, "linear", target="'y'", features="['y']")


def test_scaling_and_cluster_membership_survive_apply():
    engine = Engine()
    frame = pd.DataFrame({"x": [0., 1., 2., 60., 61., 62.], "z": list("aabbcc")},
                         index=[3, 1, 5, 1, 2, 2])
    engine.df = frame.copy()
    _example(engine, "standard", features="['x']")
    engine.apply()
    assert np.mean(engine.df.x) == pytest.approx(0, abs=1e-8)
    assert np.std(engine.df.x) == pytest.approx(1.)
    pd.testing.assert_series_equal(engine.df.z, frame.z)
    engine.undo()
    _example(engine, "kmeans", features="['x']", clusters="2")
    engine.apply()
    labels = engine.df["聚类标签"]
    assert labels.iloc[0] == labels.iloc[2] != labels.iloc[5] == labels.iloc[3]
    assert labels.index.equals(frame.index)
    engine.undo()
    pd.testing.assert_frame_equal(engine.df, frame)


def test_predict_other_table_and_new_categories():
    engine = Engine()
    engine.df = pd.DataFrame({"x": range(20), "type": ["a", "b"] * 10, "y": range(50, 70)})
    engine.df2 = pd.DataFrame({"type": ["unseen", None], "x": [11.0, np.nan], "预测_y": [4, 9]},
                              index=[91, 72])
    _example(engine, "predict_reg", target="'y'", features="['x', 'type']")
    engine.apply()
    pd.testing.assert_frame_equal(engine.df.iloc[:, :3], engine.df2)
    assert engine.df.columns[-1] == "预测_y_"
    assert np.isfinite(engine.df.iloc[:, -1]).all()


@pytest.mark.parametrize("frame", [
    pd.DataFrame(),
    pd.DataFrame({"x": [np.nan, np.inf]}),
    pd.DataFrame({"name": ["a", "b", None, "", "a", "b"]}),
    pd.DataFrame({"x": pd.array([5, 6, 7, None, 10, 18, 20], dtype="Int64")}),
    pd.DataFrame({"{{target}}": range(8), "x']; raise AssertionError(); #": ["red", "blue"] * 4}),
    pd.DataFrame({"x": [None, 1, 2, 3, np.inf, 4, 5, 6], "y": ["A", "B"] * 4}, index=[1, 1] * 4),
    pd.DataFrame({"a": ["abc", "def", "ghi"] * 4, "b": ["甲", "乙"] * 6}),
    pd.DataFrame(np.arange(24).reshape(8, 3), columns=["x", "x", 3]),
])
def test_usable_defaults_on_small_inputs(frame):
    engine = Engine()
    engine.df = frame
    menu = recipes(frame)
    assert menu
    for item in menu:
        code = _render(item)
        compile(code, item["id"], "exec")
        if item["id"] in {"ml_profile", "ml_standard", "ml_split", "ml_label", "ml_pca",
                         "ml_cls_cv", "ml_linear", "ml_logistic", "ml_onehot"}:
            try:
                preview = engine.run(code)
                json.dumps(preview, allow_nan=False)
                assert preview["canApply"]
            except Exception as exc:
                raise AssertionError(f"{item['id']}\n{code}") from exc
