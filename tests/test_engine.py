"""PandaLab 内核回归测试。安装应用依赖及 pytest 后执行 python -m pytest tests/test_engine.py。

所有表格、图片和导出结果都在内存中生成，不读取用户文件。
"""
import base64
import copy
import io
import json
import pickle
import sys
from pathlib import Path

import pandas as pd
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
from engine import Engine


@pytest.fixture
def engine():
    return Engine()


def verify(data):
    """与服务端一致地禁止非标准 JSON 浮点值，并验证行、列、索引对齐。"""
    json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf8")
    assert len(data["rows"]) == len(data["index"])
    assert len(data["chartRows"]) == len(data["chartIndex"])
    assert len(data["chartRows"]) <= 2000
    assert len(data["rows"]) <= data["total"]
    assert all(len(row) == len(data["columns"]) for row in data["rows"])
    return data


def checkpoint(engine):
    other = pickle.loads(pickle.dumps(engine))
    with pytest.raises(ValueError):
        other.page()
    return other


def test_apply_undo_reset_and_restart(engine):
    original = engine.df.copy()
    assert engine.df2 is None
    data = verify(engine.run("df.groupby('地区')['销售额'].sum()"))
    assert len(data["rows"]) == 8
    assert data["indexName"] == "地区" and data["hasIndex"]
    expected = original.loc[original["地区"] == "华东", "销售额"].sum()
    assert data["rows"][data["index"].index("华东")][0] == expected
    engine.apply()
    engine = checkpoint(engine)
    assert len(engine.df) == 8 and engine.can_undo
    engine.run("result = df.iloc[:2]")
    engine.apply()
    engine = checkpoint(engine)
    assert len(engine.df) == 2
    engine.undo()
    engine = checkpoint(engine)
    assert len(engine.df) == 8
    engine.reset()
    engine = checkpoint(engine)
    assert not engine.can_undo
    pd.testing.assert_frame_equal(original, engine.df)


def test_input_encoding_and_second_table(engine):
    engine.load("输入.csv", "甲,乙\n一,2\n二,6".encode("gb18030"))
    engine.load("二表.tsv", "甲\t丙\n一\t7\n二\t8".encode("utf-16"), second=True)
    engine = checkpoint(engine)
    assert engine.name == "输入.csv" and engine.name2 == "二表.tsv"
    expected = [["一", 2, 7], ["二", 6, 8]]
    assert engine.run("df.merge(df2)")["rows"] == expected
    engine.run("df2['丙'] = 0\ndf['乙'] = 0")
    assert engine.run("df.merge(df2)")["rows"] == expected
    engine.clear_second()
    engine = checkpoint(engine)
    assert engine.df2 is None
    assert engine.run("df")["total"] == 2
    with pytest.raises(ValueError):
        engine.load("bad.zip", b"123")
    assert engine.df.shape == (2, 2)
    assert engine.export("csv")


def test_json_and_mutable_object_isolation(engine):
    for source in ['[{"x":1},{"x":2}]', '{"x":[1,2]}', '{"x":1}\n{"x":2}']:
        engine.load("input.json", source.encode())
        assert engine.run("df")["rows"] == [[1], [2]]
    engine.load("input.json", b'[{"x":[1,2,3]}]')
    engine.run("df.iat[0,0].append(4)")
    assert engine.df.iat[0, 0] == [1, 2, 3]
    engine.load("input.jsonl", b'{"x":1}\n{"x":2}')
    assert engine.run("df")["rows"] == [[1], [2]]


def test_excel_sheet_selection(engine):
    stream = io.BytesIO()
    with pd.ExcelWriter(stream, engine="openpyxl") as writer:
        pd.DataFrame({"甲": [1, 2]}).to_excel(writer, sheet_name="原表", index=False)
        pd.DataFrame({"乙": [3]}).to_excel(writer, sheet_name="另表", index=False)
    engine.load("book.xlsx", stream.getvalue())
    engine = checkpoint(engine)
    assert engine.sheet == "原表" and engine.sheets == ["原表", "另表"]
    assert engine.run("df")["rows"] == [[1], [2]]
    engine.switch_sheet("另表")
    engine = checkpoint(engine)
    assert engine.run("df")["rows"] == [[3]]
    with pytest.raises(ValueError):
        engine.switch_sheet("不存在的表")
    assert engine.sheet == "另表"
    engine.switch_sheet(0)
    assert len(engine.df) == 2


def test_excel_literal_formulas_and_long_integers(engine):
    code = """pd.DataFrame({
        'x': [1234567890123456789],
        'f': ['=1+1'],
        'd': pd.date_range('2025', periods=1, tz='Asia/Shanghai')
    })"""
    data = verify(engine.run(code))
    assert data["rows"][0][0] == "1234567890123456789"
    frame = pd.read_excel(io.BytesIO(engine.export("xlsx")), dtype=str)
    assert frame.iloc[0, 0] == "1234567890123456789" and frame.iloc[0, 1] == "=1+1"


@pytest.mark.parametrize("fmt", ["csv", "tsv", "json", "xlsx", "parquet"])
def test_round_trip_all_rows_and_index_levels(engine, fmt):
    original = engine.df
    data = verify(engine.run("df.set_index(['日期','地区'])"))
    assert len(data["rows"]) == 100
    engine.load("result." + fmt, engine.export(fmt))
    assert engine.df.shape == original.shape
    assert list(engine.df.columns)[:2] == ["日期", "地区"]
    assert engine.df["销售额"].sum() == original["销售额"].sum()


@pytest.mark.parametrize("expr", [
    "df", "df.iloc[:0]", "df.iloc[:5,:0]", "df.iloc[:0,:0]", "df.describe()",
    "df['地区'].astype('category')", "df.info()", "df.groupby('地区')",
    "df.groupby('地区', as_index=False)", "df.groupby(['地区','日期'])['订单量']",
    "df.set_index('日期').resample('ME')",
    "df.pivot_table(index=['地区','渠道'], columns=['品类'], values=['销售额','成本'])",
    "pd.Series([None, 2, np.nan, pd.NA, pd.NaT, True, np.inf, -np.inf])",
    "pd.Series([1, None], dtype='Int64')", "pd.Series([True, None], dtype='boolean')",
    "pd.Index([1, 2, 3])", "pd.MultiIndex.from_product([[1, 2], ['a','b']], names=['x','x'])",
    "pd.MultiIndex.from_product([[1, 2], ['a','b']]).factorize()",
    "pd.MultiIndex.from_product([[1, 2], ['a','b']]).sortlevel()",
    "pd.DataFrame([['x', 1, 2]], columns=['a','a','a (2)'])",
    "pd.DataFrame({'a': [1+2j, 2+3j]})", "pd.Series([1, 2], dtype='int64[pyarrow]')",
    "np.arange(6).reshape((3, 2))", "np.float32(3.1)", "np.uint64(2**64-1)",
    "(pd.NA, pd.NaT, np.datetime64('NaT'), np.timedelta64('NaT', 'ns'))",
    "pd.date_range('2025-01', periods=3)", "pd.interval_range(start=2, end=5)",
    "pd.period_range('2025-01', periods=3, freq='M')", "pd.Series([pd.Timedelta('1D'), pd.NaT])",
    "df.dtypes", "df.groupby('地区').groups", "df.align(df.tail(4))",
    "df.columns", "df.shape", "df.size", "df.index", "df.to_dict()", "df.head().to_records()",
    "df.dropna(inplace=True)", "df.assign(new=df.销售额+1).set_index('new')",
    "np.empty((4, 0))", "[]", "list(df.head().itertuples())", "'x'", "pd.NA",
])
def test_output_shapes_and_dtypes(engine, expr):
    verify(engine.run(expr))
    assert isinstance(engine.export("csv"), bytes)


def test_result_precedence_exceptions_and_logs(engine):
    data = verify(engine.run("import warnings\nwarnings.warn('测试警告')\nresult = 5\nprint('测试输出')"))
    assert "测试警告" in data["text"] and "测试输出" in data["text"]
    assert data["rows"] == [[5]] and not data["canApply"]
    assert verify(engine.run("result=df.head(4)\nresult.head(2)"))["total"] == 2
    with pytest.raises(SyntaxError):
        engine.run("result = df[")
    with pytest.raises(ZeroDivisionError):
        engine.run("1/0")
    with pytest.raises(RuntimeError):
        engine.run("raise SystemExit")
    assert engine.page()["total"] == 2
    assert engine.run("df['销售额'] = 1")["rows"][0][4] == 1
    assert engine.df.iloc[0, 4] != 1
    assert engine.run("result = 9007199254740993")["rows"] == [["9007199254740993"]]


def test_paging_beyond_chart_limit(engine):
    data = verify(engine.run("pd.DataFrame({'x': range(9000)})"))
    assert data["total"] == 9000 and len(data["chartRows"]) == 2000
    assert verify(engine.page(8997, 10))["rows"] == [[8997], [8998], [8999]]
    assert verify(engine.page(9000, 10))["rows"] == []
    assert len(json.loads(engine.export("json"))) == 9000


def test_plots_and_figure_cleanup(engine):
    data = verify(engine.run("df.groupby('地区')['销售额'].sum().plot.bar()"))
    assert base64.b64decode(data["images"][0]).startswith(b"\x89PNG")
    assert not engine.run("df")["images"]
    code = "plt.figure(); plt.plot([1,2]); plt.figure(); plt.plot([3,4]); plt.show()"
    data = verify(engine.run(code))
    assert len(data["images"]) == 2


@pytest.mark.parametrize("style", [
    "df.head(5).style.highlight_max(color='#00ff00')",
    "df.style.background_gradient()",
    "df.style.hide(axis='index').format({'销售额': '{:,}'})",
    "df.style.bar(subset=['成本'])",
    "df.groupby(['地区','渠道']).agg({'销售额': ['sum','mean']}).style.highlight_max()",
])
def test_styler_preview(engine, style):
    data = verify(engine.run(style))
    assert len(data["images"]) == 1, data["text"]
    raw = base64.b64decode(data["images"][0])
    with Image.open(io.BytesIO(raw)) as image:
        assert image.height < 1200
        if "00ff00" in style:
            assert any(color == (0, 255, 0) for _, color in image.getcolors(maxcolors=100000))


def test_staging_does_not_mutate_committed_state(engine):
    engine.run("df.head(3)")
    stage = copy.copy(engine)
    stage.apply()
    assert not engine.can_undo and engine.page()["total"] == 3
    assert len(engine.df) > 3
    for op in ["undo", "reset"]:
        trial = copy.copy(stage)
        getattr(trial, op)()
        assert not trial.can_undo
        assert stage.can_undo and len(stage.df) == 3
    trial = copy.copy(stage)
    trial.load("ok.csv", b"a,b\n1,2")
    assert stage.can_undo and not trial.can_undo
