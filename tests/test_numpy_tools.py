"""Exercise generated NumPy code in the real PandaLab execution environment."""
import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
from engine import Engine
from numpy_tools import recipes


def render(item, **overrides):
    fields = {p["key"]: p["value"] for p in item["params"]}
    assert set(re.findall(r"\{\{(\w+)\}\}", item["code"])) == fields.keys()
    assert len(item["params"]) == len(fields)
    assert overrides.keys() <= fields.keys()
    for field in item["params"]:
        if "options" in field:
            assert field["value"] in {o["value"] for o in field["options"]}
    fields.update(overrides)
    return re.sub(r"\{\{(\w+)\}\}", lambda match: fields[match[1]], item["code"])


def run(df, uid, **params):
    kernel = Engine()
    kernel.df = df
    item = next(x for x in recipes(df) if x["id"] == "np_" + uid)
    preview = kernel.run(render(item, **params))
    return kernel.result_frame(preview["previewId"])


def frames():
    demo = Engine().df
    yield pytest.param(demo, id="demo")
    yield pytest.param(demo.head(20).convert_dtypes(dtype_backend="pyarrow"), id="arrow")
    yield pytest.param(demo.head(0), id="no-rows")
    yield pytest.param(pd.DataFrame(), id="no-columns")
    yield pytest.param(pd.DataFrame({"x": [45]}), id="single")
    yield pytest.param(pd.DataFrame({"a": [1], "b": [-2]}), id="single-pair")
    yield pytest.param(pd.DataFrame({"a": [True, False], "b": ["甲", None]}), id="text")
    yield pytest.param(pd.DataFrame({"x": pd.array([1, None, 3], dtype="Int64"),
                                    "y": [np.nan, 2., np.inf]}), id="no-finite-pairs")
    yield pytest.param(pd.DataFrame({"a": [np.nan, np.nan], "b": [-np.inf, np.inf]}), id="invalid")
    yield pytest.param(pd.DataFrame({"z": [2j, 3-4j]}), id="complex")
    yield pytest.param(pd.DataFrame([[1, 2], [3, 4]], columns=["x", "x"]), id="duplicates")
    yield pytest.param(pd.DataFrame([[1, 2], [3, 4]], columns=pd.MultiIndex.from_product([["x"], [1, 2]])),
                       id="multiindex")
    yield pytest.param(pd.DataFrame([range(300), range(300)]), id="wide")
    yield pytest.param(pd.DataFrame({"{{col}}": [2, 8], "x']; raise Exception('injected');#": [1, 3]}),
                       id="untrusted-labels")


@pytest.mark.parametrize("frame", list(frames()))
def test_all_default_recipes(frame):
    kernel = Engine()
    kernel.df = frame
    original = frame.copy(deep=True)
    items = recipes(frame)
    json.dumps(items, allow_nan=False)
    assert items and len(items) == len({i["id"] for i in items})
    for item in items:
        assert item["id"].startswith("np_") and item["api"].startswith("numpy.")
        target = np
        for name in item["api"].split(".")[1:]:
            target = getattr(target, name)
        assert callable(target)
        code = render(item)
        try:
            preview = kernel.run(code)
            assert preview["canApply"]
            json.dumps(preview, allow_nan=False)
        except Exception as exc:
            raise AssertionError(f"{item['id']} failed\n{code}") from exc
    pd.testing.assert_frame_equal(original, kernel.df)


def test_summary_editing_and_integer_precision():
    df = pd.DataFrame({"收入": [3., 6., None, 12.], "支出": [1, 4, 7, 10]})
    assert run(df, "mean").iloc[0, 0] == 7
    assert run(df, "mean", col="'支出'").iloc[0, 0] == 5.5
    assert run(df, "histogram", bins="2")["频数"].sum() == 3
    assert run(df, "std", ddof="1").iloc[0, 0] == pytest.approx(df["收入"].std())
    big = pd.DataFrame({"a": pd.array([2**62 + 1, 2**62 + 3, None], dtype="Int64")})
    assert run(big, "sum").iat[0, 0] == 2**63 + 4
    assert run(big, "ptp").iat[0, 0] == 2


def test_series_alignment_and_math():
    frame = pd.DataFrame({"x": [6, -2, 1, 5], "y": [3, 0, -1, 4]}, index=[9, 1, 1, 3])
    ratio = run(frame, "divide")
    assert ratio.index.equals(frame.index)
    np.testing.assert_allclose(ratio.iloc[:, 0], [2, np.nan, -1, 1.25], equal_nan=True)
    np.testing.assert_allclose(run(frame, "clip", low="0", high="4").iloc[:, 0], [4, 0, 1, 4])
    np.testing.assert_allclose(run(frame, "sqrt").iloc[:, 0], [np.sqrt(6), np.nan, 1, np.sqrt(5)])
    assert run(frame, "top", n="2")["x"].tolist() == [6, 5]
    assert run(frame, "top", n="0").empty
    assert run(frame, "dot").iat[0, 0] == 37
    np.testing.assert_allclose(run(frame, "svd").iloc[:, 0], np.linalg.svd(frame, compute_uv=False))


def test_real_spectrum_and_sampling():
    frame = pd.DataFrame({"wave": np.cos(2*np.pi*np.arange(100)/5)})
    spectrum = run(frame, "rfft")["幅度"]
    assert spectrum.idxmax() == pytest.approx(.2)
    assert spectrum.max() == pytest.approx(1.0)
    np.testing.assert_allclose(run(frame, "lowpass").iloc[:, 0], 0, atol=1e-12)
    sample = run(frame, "choice", n="14", seed="2026")
    assert len(sample) == sample.index.nunique() == 14
    pd.testing.assert_frame_equal(sample, run(frame, "choice", n="14", seed="2026"))
