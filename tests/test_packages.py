"""The search index and one-click examples must be scoped to the selected library."""
import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import pytest
import scipy
import sklearn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
from engine import Engine
from packages import package_catalog, package_info


def render(item):
    params = {param['key']: param['value'] for param in item['params']}
    assert params.keys() == set(re.findall(r"\{\{(\w+)\}\}", item["code"])), item["api"]
    return re.sub(r'\{\{(\w+)\}\}', lambda m: params[m[1]], item['code'])


@pytest.mark.parametrize("key,names", [
    ("numpy", ["numpy.mean", "numpy.ndarray.reshape", "numpy.random.Generator.normal",
               "numpy.linalg.svd", "numpy.fft.fft", "numpy.load"]),
    ("scipy", ["scipy.stats.norm.pdf", "scipy.stats.zscore", "scipy.signal.find_peaks",
               "scipy.optimize.minimize", "scipy.integrate.quad"]),
    ("sklearn", ["sklearn.linear_model.LinearRegression", "sklearn.linear_model.LogisticRegression",
                 "sklearn.ensemble.RandomForestClassifier", "sklearn.cluster.KMeans",
                 "sklearn.decomposition.PCA", "sklearn.utils.multiclass.type_of_target"]),
])
def test_package_index_and_examples(key, names):
    e = Engine()
    baseline = e.df.copy()
    data = package_catalog(key, e.df)
    json.dumps(data, allow_nan=False)
    items = data["library"]
    apis = {item["api"] for item in items}
    assert len(apis) == len(items) == len({x["id"] for x in items})
    assert set(names) <= apis
    assert {op["api"] for op in data["recipes"]} <= apis
    assert all(name.startswith(key + ".") for name in apis)
    assert all(item["manual"] for item in items if item["name"].startswith(("save", "load", "fetch_")))
    for item in items:
        code = render(item)
        compile(code, item["api"], "exec")
        if not item.get("manual"):
            output = e.run(code)
            json.dumps(output, allow_nan=False)
            assert output["canApply"], item["api"]
    pd.testing.assert_frame_equal(e.df, baseline)


def test_versions_aliases_and_invalid_package():
    expected = dict(pandas=pd, numpy=np, scipy=scipy, sklearn=sklearn)
    assert {k: v["version"] for k, v in package_info().items()} == {
        k: v.__version__ for k, v in expected.items()
    }
    e = Engine()
    assert e.run("np.mean(sp.stats.zscore([1.,2.,3.]))")["rows"] == [[0.0]]
    assert e.run("sklearn.__version__")["rows"] == [[sklearn.__version__]]
    with pytest.raises(ValueError):
        package_catalog("os", e.df)


def test_selection_uses_the_new_data_and_isolated_snapshots():
    df = pd.DataFrame({"x": [1, 4, 7, 10], "y": [1, 8, 9, 20]})
    e = Engine()
    e.df = df
    current = {op["api"]: op for op in package_catalog("numpy", df)["library"]}
    assert e.run(render(current["numpy.mean"]))["rows"][0][0] == 5.5
    e.run("result = df.rename(columns={'x':'new_x'})")
    e.apply()
    changed = {op["api"]: op for op in package_catalog("numpy", e.df)["library"]}
    assert "new_x" in render(changed["numpy.mean"])
    assert "new_x" not in render(current["numpy.mean"])
