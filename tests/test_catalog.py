"""Exercise the Chinese operation panel against real in-memory pandas data."""

import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
from catalog import recipes
from engine import Engine


def _render(item, **changes):
    """The editor interpolates Python literals once, including unusual field names."""
    fields = {p["key"]: p["value"] for p in item["params"]}
    assert len(fields) == len(item["params"])
    assert set(re.findall(r"\{\{(\w+)\}\}", item["code"])) == fields.keys()
    for field in item["params"]:
        if "options" in field:
            assert field["value"] in {option["value"] for option in field["options"]}
    assert changes.keys() <= fields.keys()
    fields.update(changes)
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fields[m[1]], item["code"])


def _cases():
    demo = Engine().df
    rows = [[1, 2, 3], [4, 5, 6]]

    def pair(values):
        return pd.DataFrame({"x": values, "y": [2., 3., 6.]})

    cases = {
        "demo": demo,
        "empty": pd.DataFrame(),
        "no_rows": demo.iloc[:0],
        "text": pd.DataFrame({"name": ["a", "b", None], "col": ["a", "b", "c"]}),
        "date_text": pair(["2026-05-01", "2026-05-03", None]),
        "one_column": pd.DataFrame({"a": [0, 1, 2]}),
        "single_cell": pd.DataFrame({"a": [44]}),
        "nullable": pd.DataFrame({
            "test": pd.array([1, None, 2, 3], dtype="Int64"),
            "hi": pd.array(["a", None, "b", "c"], dtype="string"),
        }),
        "all_nan": pd.DataFrame(np.nan, columns=list("abc"), index=range(3)),
        "duplicates": pd.DataFrame(rows, columns=["a", "a", "b"]),
        "multi_columns": pd.DataFrame(
            rows, columns=pd.MultiIndex.from_tuples([("a", 1), ("b", 2), ("b", 3)])
        ),
        "integer_names": pd.DataFrame(rows),
        "quoted_names": pd.DataFrame({
            "{{col}}": [1, 2, 3], "abc\n\\'''$&": [1, 2, 4], "sale": ["{{x}}", "abc", "xyz"]
        }),
        "bool": pair([True, False, None]),
        "nested_json": pd.DataFrame({"x": [[1], [2], []], "y": [{"a": 1}, {"a": 3}, None]}),
        "category": pair(pd.Categorical(["a", "b", "b"])),
        "timezone": pair(pd.date_range("2025-02-01", periods=3, tz="Asia/Shanghai")),
        "index_collision": pair([1, 1, 2]).set_index("x", drop=False),
        "arrow": demo.head(30).convert_dtypes(dtype_backend="pyarrow"),
        "nat": pair([pd.NaT] * 3),
        "period": pair(pd.period_range("2025-01-01", periods=3, freq="M")),
        "delta": pair(pd.timedelta_range("1h", periods=3, freq="h")),
        "delta_only": pd.DataFrame({"x": pd.timedelta_range("1h", periods=3, freq="h")}),
        "interval": pair(pd.interval_range(0, 3)),
        "mixed": pair([1, "x", True]),
        "uint": pair(np.array([0, 1, 2], dtype="uint64")),
        "bool_only": pd.DataFrame({"x": [True, False, True]}),
        "numeric_key": pair([1., 2., 3.]),
        "summary_name": pd.DataFrame({"统计值": [1., 2., 3.]}),
        "index_name": pd.DataFrame({"index": [1., 2., 3.], "index_2": [1., 1., 1.]}),
        "infinity": pd.DataFrame({"x": ["a", "b", "c"], "y": [1., np.inf, -np.inf]}),
        "multi_index": demo.head(40).set_index(["日期", "地区"]),
        "none": pair([None] * 3),
        "offsets": pair(["2026-05-01T01:00+08:00", "2026-05-01T02:00+01:00", None]),
        "mixed_datetime": pair(["2026-05-01T01:00+08:00", "2026-05-01T02:00", None]),
    }
    for label, frame in cases.items():
        yield pytest.param(frame, None, id=label)
    yield pytest.param(
        demo.head(20), pd.DataFrame({"地区": ["华南", "华北", "华南"], "销售额": [1, 2, 3]}),
        id="second_table",
    )
    yield pytest.param(demo.head(20), pd.DataFrame({"key": [1, 2, 3]}), id="distinct_keys")
    yield pytest.param(
        pd.DataFrame({"x": ["a", "b", "c"], "x_副表": [1, 2, 3]}),
        pd.DataFrame({"x": ["a", "b", "c"]}), id="suffix_collision",
    )


@pytest.mark.parametrize(("frame", "second"), list(_cases()))
def test_each_available_button_with_default_parameters(frame, second):
    menu = recipes(frame, second)
    json.dumps(menu, allow_nan=False)
    assert menu and len({item["id"] for item in menu}) == len(menu)
    engine = Engine()
    engine.df, engine.df2 = frame, second
    for item in menu:
        code = _render(item)
        try:
            output = engine.run(code)
            json.dumps(output, allow_nan=False)
            assert output["canApply"]
        except Exception as exc:
            raise AssertionError(f"{item['id']}\n{code}") from exc


def test_default_grouping_and_parameter_edits():
    engine = Engine()
    menu = recipes(engine.df)
    assert len(menu) >= 140
    assert len({item["group"] for item in menu}) >= 12
    operation = next(item for item in menu if item["id"] == "group_sum")
    assert operation["chart"] == "bar"
    original = engine.df.copy()
    for group, value, asc, changes in [
        ("地区", "销售额", False, {}),
        ("渠道", "成本", True, dict(by="'渠道'", col="'成本'", asc="True")),
    ]:
        output = engine.run(_render(operation, **changes))
        expected = original.groupby(group)[value].sum().sort_values(ascending=asc)
        assert output["rows"] == [list(row) for row in expected.items()]
        assert [column["name"] for column in output["columns"]] == [group, value]
        pd.testing.assert_frame_equal(original, engine.df)


def test_merge_avoids_many_to_many_expansion():
    engine = Engine()
    engine.df = pd.DataFrame({"key": ["a", "a", "b"], "x": [1, 2, 3]})
    engine.df2 = pd.DataFrame({"key": ["a", "a"], "label": ["first", "second"]})
    operation = next(i for i in recipes(engine.df, engine.df2) if i["id"] == "merge")
    output = engine.run(_render(operation))
    assert output["total"] == 3
    assert [row[-1] for row in output["rows"]] == ["first", "first", None]
