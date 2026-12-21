"""Validate SciPy recipes through the same engine used by the Python editor."""

import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
from engine import Engine
from scipy_tools import recipes


def _render(op, **changes):
    values = {p["key"]: p["value"] for p in op["params"]}
    assert len(values) == len(op["params"])
    assert set(re.findall(r"\{\{(\w+)\}\}", op["code"])) == values.keys()
    for p in op["params"]:
        if "options" in p:
            assert p["value"] in {o["value"] for o in p["options"]}
    assert changes.keys() <= values.keys()
    values.update(changes)
    return re.sub(r"\{\{(\w+)\}\}", lambda match: values[match[1]], op["code"])


def _cases():
    demo = Engine().df
    for name, frame in {
        "demo": demo,
        "empty": pd.DataFrame(),
        "no_rows": demo.iloc[:0],
        "all_na": pd.DataFrame({"全空": [np.nan, np.inf, -np.inf]}),
        "text": pd.DataFrame({"类别": ["a", "b", None, "b"]}),
        "single": pd.DataFrame({"金额": [1]}),
        "short": pd.DataFrame({"索引": [1, 2], "观测": [2, 3]}),
        "constant": pd.DataFrame({"a": [0] * 6, "b": [2] * 6}),
        "nullable": pd.DataFrame({"x": pd.array([1, None, 4, 6, 8], dtype="Int64")}),
        "unpaired": pd.DataFrame({"x": [1., 2., None, None], "y": [None, None, 2., 7.]}),
        "arrow": demo.head(40).convert_dtypes(dtype_backend="pyarrow"),
        "duplicate": pd.DataFrame([[1, 2], [4, 3], [2, 6]], columns=["x", "x"]),
        "multi": demo.iloc[:10].set_index(["地区", "品类"]),
        "multicol": pd.DataFrame({("a", 1): [2, 4, 3], ("b", 1): [3, 2, 6]}),
        "quoted": pd.DataFrame({"{{y}}": [2, 4, 3], "x']\nraise AssertionError()\n#": [3, 2, 6]}),
    }.items():
        yield pytest.param(frame, id=name)


@pytest.mark.parametrize("frame", list(_cases()))
def test_scipy_default_buttons(frame):
    engine = Engine()
    engine.df = frame
    original = frame.copy()
    menu = recipes(frame)
    assert menu and len({op["id"] for op in menu}) == len(menu)
    json.dumps(menu, allow_nan=False)
    for op in menu:
        assert op["api"].startswith("scipy.") and op["id"].startswith("sp_")
        assert "from scipy" in op["code"] and "$fn" not in op["code"]
        code = _render(op)
        try:
            output = engine.run(code)
            assert output["canApply"] and output["columns"]
            json.dumps(output, allow_nan=False)
        except Exception as exc:
            raise AssertionError(f"{op['id']}\n{code}") from exc
    pd.testing.assert_frame_equal(engine.df, original)


def _run(engine, key, **options):
    op = next(x for x in recipes(engine.df) if x["id"] == "sp_" + key)
    return engine.run(_render(op, **options))


def test_zscore_switch_column_and_apply_without_index_loss():
    engine = Engine()
    assert len(recipes(engine.df)) >= 60
    engine.df = pd.DataFrame({"a": [3, 4, 5, 6], "b": [1, np.nan, 2, 3]}, index=[3, 2, 2, 7])
    out = _run(engine, "zscore", col="'b'", ddof="1")
    assert out["index"] == [3, 2, 2, 7]
    assert out["rows"] == [[-1, 1], [None, None], [0, 2], [1, 3]]
    engine.apply()
    assert _run(engine, "norm", col="'Z 分数'", ord="1")["rows"] == [[2.0]]


def test_finite_pairs_regression_and_distance():
    engine = Engine()
    engine.df = pd.DataFrame({"x": [1., np.nan, 2., 3., 4.], "y": [3., 99., 5., 7., np.inf]})
    count, corr, _ = _run(engine, "pearsonr")["rows"][0]
    assert count == 3 and corr == pytest.approx(1.)
    slope, intercept, _, _ = _run(engine, "linregress")["rows"][0]
    assert (slope, intercept) == pytest.approx((2, 1))
    assert _run(engine, "euclidean")["rows"][0] == pytest.approx([3, np.sqrt(29)])
    np.testing.assert_allclose(_run(engine, "svdvals")["rows"],
                               np.linalg.svd([[1, 3], [2, 5], [3, 7]], compute_uv=False)[:, None])


def test_interpolation_sampling_and_probability_mass():
    engine = Engine()
    engine.df = pd.DataFrame({"y": [0., np.nan, 2., 3., 4.]})
    assert _run(engine, "make_interp_spline", n="3")["rows"] == [[0.], [2.], [4.]]
    assert _run(engine, "trapezoid", dx="2")["rows"] == [[16.]]
    assert _run(engine, "cumulative_simpson")["rows"][-1] == pytest.approx([8.])
    assert _run(engine, "minimize_scalar")["rows"][0][0] == pytest.approx(2.25)
    masses = _run(engine, "binom_pmf", p="0.5", n="2")["rows"]
    np.testing.assert_allclose(masses, [[.25], [.5], [.25]])
    engine.df = pd.DataFrame({"signal": np.sin(2 * np.pi * np.arange(100) * .1)})
    fft = _run(engine, "rfft", rate="20")
    assert fft["index"][np.argmax(fft["rows"])] == pytest.approx(2.)
