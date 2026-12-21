"""State and Python execution for the local pandas panel.

Run this in the panel worker. User code is trusted local Python, with the same
permissions as the person launching the application.
"""

import ast
import base64
import csv
import datetime as dt
import importlib
import io
import json
import linecache
import math
import secrets
import re
import time
import warnings
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure


plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.figsize"] = (8.8, 4.2)
_BOOKS = {".xlsx", ".xlsm", ".xls", ".xlsb", ".ods", ".xltx"}
_LIMIT = 4096


def _demo():
    rng = np.random.default_rng(721)
    regions = {"华东": 165, "华南": 137, "华北": 111, "西南": 84,
               "华中": 98, "东北": 65, "西北": 47, "港澳": 56}
    channels = {"线上": 1.45, "门店": 1, "分销": 0.72}
    prices = {"数码": 220, "家居": 140, "服饰": 105, "运动": 165}
    rows = []
    for i, month in enumerate(pd.date_range("2025-01-01", periods=12, freq="MS")):
        season = [1, .77, .92, .96, 1.13, 1.36, .96, 1.02, 1.06, 1.14, 1.58, 1.31][i]
        for region, scale in regions.items():
            for channel, weight in channels.items():
                for category, price in prices.items():
                    day = month + pd.Timedelta(days=int(rng.integers(0, month.days_in_month)))
                    units = round(scale * weight * season * rng.uniform(.16, .40))
                    income = round(units * price * rng.uniform(.84, 1.16))
                    cost = round(income * rng.uniform(.48, .83))
                    rows.append((day, region, channel, category, income, cost, units))
    columns = ["日期", "地区", "渠道", "品类", "销售额", "成本", "订单量"]
    return pd.DataFrame(rows, columns=columns).sort_values("日期", ignore_index=True)


def _read_text(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030")


def _read_file(name, data, sheet):
    ext = Path(name).suffix.lower()
    if ext in _BOOKS:
        try:
            with pd.ExcelFile(io.BytesIO(data)) as book:
                sheets = book.sheet_names
                current = sheets[sheet] if isinstance(sheet, int) else sheet
                return book.parse(current), sheets, current
        except ImportError as exc:
            raise ValueError(f"缺少 {ext} 文件的读取组件，请先另存为 .xlsx 后再导入。") from exc
    if ext in {".csv", ".txt", ".tsv"}:
        text = _read_text(data)
        sep = "\t" if ext == ".tsv" else ","
        if ext != ".tsv":
            try:
                sep = csv.Sniffer().sniff(text[:8192], delimiters=",\t;|").delimiter
            except csv.Error:
                pass
        frame = pd.read_csv(io.StringIO(text), sep=sep)
    elif ext in {".json", ".jsonl", ".ndjson"}:
        text = _read_text(data)
        if ext == ".json":
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                frame = pd.read_json(io.StringIO(text), lines=True)
            else:
                if isinstance(obj, dict) and {"schema", "data"} <= obj.keys():
                    frame = pd.read_json(io.StringIO(text), orient="table")
                elif isinstance(obj, dict) and {"columns", "data"} <= obj.keys():
                    frame = pd.read_json(io.StringIO(text), orient="split")
                elif isinstance(obj, dict) and all(pd.api.types.is_scalar(v) for v in obj.values()):
                    frame = pd.DataFrame([obj])
                else:
                    frame = pd.DataFrame(obj)
        else:
            frame = pd.read_json(io.StringIO(text), lines=True)
    elif ext in {".parquet", ".pq"}:
        frame = pd.read_parquet(io.BytesIO(data))
    elif ext == ".feather":
        frame = pd.read_feather(io.BytesIO(data))
    elif ext == ".orc":
        frame = pd.read_orc(io.BytesIO(data))
    else:
        raise ValueError("请选择 CSV、TSV、Excel、JSON、Parquet、Feather 或 ORC 文件。")
    return frame, [], None


def _copy(frame):
    """pandas' deep copy still shares mutable objects inside object columns."""
    result = frame.copy(deep=True)
    for i, dtype in enumerate(frame.dtypes):
        if pd.api.types.is_object_dtype(dtype):
            values = deepcopy(frame.iloc[:, i].to_numpy(copy=True))
            result.isetitem(i, pd.Series(values, index=frame.index, dtype=object))
    return result


def _execute(code, env):
    filename = "<panel>"
    linecache.cache[filename] = (len(code), None, code.splitlines(keepends=True), filename)
    tree = ast.parse(code, filename)
    # Alias resolution is independent of the browsed menu. Import the heavier
    # libraries only for snippets that actually reference them.
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    for alias, module in (("sp", "scipy"), ("scipy", "scipy"), ("sklearn", "sklearn"),
                          ("numpy", "numpy"), ("pandas", "pandas")):
        if alias in names:
            env[alias] = importlib.import_module(module)
    # A bare expression works like the last cell of a notebook. If it is a
    # print() or an in-place operation, fall back to result or the edited df.
    if tree.body and isinstance(tree.body[-1], ast.Expr):
        last = tree.body[-1]
        capture = ast.Assign(targets=[ast.Name(id="__panel_value__", ctx=ast.Store())],
                             value=last.value)
        tree.body[-1] = ast.copy_location(capture, last)
        ast.fix_missing_locations(tree)
    try:
        exec(compile(tree, filename, "exec"), env)
    except SystemExit as exc:
        raise RuntimeError("代码调用了 exit()，已停止执行。") from exc
    value = env.get("__panel_value__")
    if value is None:
        value = env.get("result")
    return env.get("df") if value is None else value


def _style_preview(style):
    """Render a bounded Styler preview without sending source HTML or CSS to the browser."""
    from matplotlib import font_manager
    from PIL import Image, ImageColor, ImageDraw, ImageFont

    # pandas' rendering dictionary includes formatted strings, hide() flags,
    # and CSS rules. Ignore CSS not understood by this static image preview.
    view = style._render(False, False, max_rows=18, max_cols=12)
    cells = [[cell for cell in row if cell.get("is_visible", True)][:16]
             for row in (view["head"] + view["body"])[:23]]
    if not any(cells):
        return None
    rules = {}
    for key in ("cellstyle", "cellstyle_columns", "cellstyle_index"):
        for rule in view.get(key, []):
            for selector in rule["selectors"]:
                rules[selector] = dict(rule["props"])

    def color(name, default):
        try:
            return ImageColor.getrgb(name) if name else default
        except (ValueError, TypeError):
            return default

    fonts = [ImageFont.truetype(font_manager.findfont(
        font_manager.FontProperties(weight=weight)), size=20) for weight in ("normal", "bold")]
    widths = [76] * max(len(row) for row in cells)
    for row in cells:
        for j, cell in enumerate(row):
            text = str(_cell(cell["display_value"])).replace("\n", " ")
            cell["text"] = text if len(text) <= 22 else text[:21] + "…"
            widths[j] = max(widths[j], int(fonts[1].getlength(cell["text"])) + 42)
    row_height = 50
    canvas = Image.new("RGB", (sum(widths), len(cells) * row_height), "#ffffff")
    draw = ImageDraw.Draw(canvas)
    for i, row in enumerate(cells):
        x, y = 0, i * row_height
        for cell, width in zip(row, widths):
            css = rules.get(cell.get("id"), {})
            header = cell["type"] == "th"
            fill = color(css.get("background-color"), "#eef3f8" if header else "#ffffff")
            ink = color(css.get("color"), "#334155" if header else "#172536")
            draw.rectangle((x, y, x + width - 1, y + row_height - 1), fill, "#e1e8ed")
            bg = css.get("background", "")
            bar = re.search(r"([#\w]+) ([.\d]+)%, transparent", bg)
            if bar and "linear-gradient" in bg:
                stop = min(1, float(bar[2]) / 100)
                if width * stop > 1:
                    draw.rectangle((x + 1, y + 6, x + int(width * stop), y + row_height - 6),
                                   color(bar[1], "#c2deff"))
            bold = header or css.get("font-weight") in {"bold", "700"}
            draw.text((x + width / 2, y + row_height / 2), cell["text"], font=fonts[bold],
                      fill=ink, anchor="mm")
            x += width
    stream = io.BytesIO()
    canvas.save(stream, format="PNG")
    return base64.b64encode(stream.getvalue()).decode("ascii")


def _is_style(value):
    return type(value).__module__.startswith("pandas.io.formats.style") and hasattr(value, "data")


def _render_figures(value):
    figures = [plt.figure(i) for i in plt.get_fignums()]
    if isinstance(value, Axes):
        value = value.figure
    if isinstance(value, Figure) and value not in figures:
        figures.append(value)
    images = []
    if _is_style(value):
        try:
            preview = _style_preview(value)
            if preview:
                images.append(preview)
                print("样式快照最多显示前 18 行、12 列，表格中可查看完整数据。")
        except (AttributeError, TypeError, IndexError, KeyError, ValueError, OSError) as exc:
            print(f"无法预览该样式，已显示对应数据。{exc}")
    for fig in figures:
        stream = io.BytesIO()
        fig.savefig(stream, dpi=135, format="png", bbox_inches="tight")
        images.append(base64.b64encode(stream.getvalue()).decode("ascii"))
    return images


def _is_plot(value):
    if isinstance(value, (Axes, Figure)):
        return True
    if isinstance(value, np.ndarray):
        return value.size > 0 and isinstance(value.flat[0], Axes)
    if isinstance(value, (tuple, list, dict)) and value:
        first = next(iter(value.values())) if isinstance(value, dict) else value[0]
        return isinstance(first, (Axes, Figure))
    return False


def _index_frame(index):
    if isinstance(index, pd.MultiIndex):
        return index.to_frame(index=False, allow_duplicates=True)
    return index.to_frame(index=False, name=index.name if index.name is not None else "索引")


def _check_categories(array):
    # CategoricalDtype.empty() can contain uninitialised codes. Iterating it
    # without checking the bounds first can terminate the Python process.
    codes = array.codes
    if codes.size and (codes.min() < -1 or codes.max() >= len(array.categories)):
        raise ValueError("分类编码超出范围，请先为分类数组赋值。")


def _to_frame(value, df):
    typing = pd.api.typing
    if isinstance(value, (pd.Categorical, pd.CategoricalIndex)):
        _check_categories(value)
    if isinstance(value, pd.DataFrame):
        return value, True
    if isinstance(value, pd.Series):
        return value.to_frame(name=value.name if value.name is not None else "值"), True
    if isinstance(value, pd.Index):
        return _index_frame(value), True
    if isinstance(value, (typing.SeriesGroupBy, typing.DataFrameGroupBy, typing.Resampler)):
        print("已按分组显示每组的记录数。")
        counts = value.size()
        if isinstance(counts, pd.Series):
            return counts.to_frame(name="记录数"), True
        return counts, True
    if _is_style(value):
        return value.data, True
    if _is_plot(value):
        return df, False
    if isinstance(value, dict):
        try:
            return pd.DataFrame(value), True
        except (ValueError, TypeError):
            return pd.DataFrame(list(value.items()), columns=["键", "值"]), True
    if isinstance(value, tuple) and value and all(isinstance(v, (pd.DataFrame, pd.Series)) for v in value):
        labels = [f"结果 {i + 1}" for i in range(len(value))]
        return pd.concat(value, axis=1, keys=labels), True
    if isinstance(value, tuple) and value and all(
            isinstance(v, (pd.Index, np.ndarray)) and v.ndim == 1 for v in value):
        return pd.DataFrame({f"结果 {i + 1}": pd.Series(v.to_flat_index() if isinstance(v, pd.MultiIndex) else v)
                             for i, v in enumerate(value)}), True
    if isinstance(value, (list, tuple, range, pd.api.extensions.ExtensionArray)):
        try:
            return pd.DataFrame(value), True
        except (ValueError, TypeError):
            return pd.DataFrame({"值": list(value)}), True
    if isinstance(value, np.ndarray):
        if value.ndim in (1, 2):
            return pd.DataFrame(value), True
        if value.ndim == 0:
            value = value.item()
    if not pd.api.types.is_scalar(value):
        value = str(value)
    return pd.DataFrame({"结果": [value]}), False


def _short(value):
    text = str(value)
    return text if len(text) <= _LIMIT else text[:_LIMIT] + "…"


def _cell(value):
    """JSON primitives only; never round an integer to fit a JS number."""
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, str):
        return _short(value)
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, np.datetime64):
        value = pd.Timestamp(value)
        if value is pd.NaT:
            return None
    if isinstance(value, np.timedelta64):
        return None if np.isnat(value) else str(pd.Timedelta(value))
    if isinstance(value, (int, np.integer)):
        return int(value) if -(2**53) < int(value) < 2**53 else str(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None if math.isnan(value) else str(value)
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ").removesuffix(" 00:00:00")
    if isinstance(value, tuple):
        return _short(" / ".join(str(_cell(v)) for v in value))
    return _short(value)


def _unique_labels(columns):
    used, serials, names = set(), {}, []
    for i, value in enumerate(columns):
        label = _cell(value)
        base = f"列 {i + 1}" if label is None or label == "" else str(label)
        name = base
        while name in used:
            serials[base] = serials.get(base, 1) + 1
            name = f"{base} ({serials[base]})"
        used.add(name)
        names.append(name)
    return names


def _numeric(dtype):
    types = pd.api.types
    return types.is_numeric_dtype(dtype) and not (types.is_bool_dtype(dtype) or types.is_complex_dtype(dtype))


def _rows(frame):
    if frame.shape[1] == 0:
        return [[] for _ in range(len(frame))]
    return [[_cell(x) for x in row] for row in frame.itertuples(index=False, name=None)]


def _has_index(frame):
    idx = frame.index
    return not (isinstance(idx, pd.RangeIndex) and idx.start == 0 and idx.step == 1 and idx.name is None)


def _for_export(frame):
    # Keep real index levels in every format. Flatten duplicate and hierarchical
    # column names consistently so spreadsheet and JSON consumers lose no fields.
    output = frame.reset_index(drop=True)
    if _has_index(frame):
        levels = _index_frame(frame.index)
        levels.columns = [n if n is not None else f"索引 {i + 1}"
                          for i, n in enumerate(frame.index.names)]
        if frame.index.nlevels == 1 and frame.index.name is None:
            levels.columns = ["索引"]
        output = pd.concat([levels, output], axis=1)
    output.columns = _unique_labels(output.columns)
    return output


class Engine:
    """The input snapshot changes only on load, apply, undo, or reset."""

    def __init__(self):
        self.name, self.name2 = "销售明细.csv", ""
        self.source_id = self.secondary_id = None
        self.df = self._original = _demo()
        self.df2 = None
        self.sheets, self.sheet, self._book = [], None, None
        self._history = []
        self._clear()

    def _clear(self):
        self._result = None
        self._meta = {}

    @property
    def can_undo(self):
        return bool(self._history)

    def load(self, filename: str, data: bytes, second: bool = False, sheet=0):
        self.import_source(filename, data, second=second, sheet=sheet)
        return {}

    def set_frame(self, frame, name, *, second=False, source_id=None, sheets=None, sheet=None, book=None):
        """Install a complete table without converting its index or dtypes via a file."""
        if second:
            self.secondary_id = source_id
            self.df2, self.name2 = frame, name
        else:
            self.source_id = source_id
            self.df = self._original = frame
            self.name, self.sheets, self.sheet = name, sheets or [], sheet
            self._book = book
            self._history = []
        self._clear()

    def import_source(self, filename, data, second=False, sheet=0):
        """Read and keep workbook metadata even when importing into df2."""
        filename = Path(filename).name
        frame, sheets, current = _read_file(filename, data, sheet)
        self.set_frame(frame, filename, second=second, sheets=sheets, sheet=current,
                       book=data if sheets else None)
        return frame, sheets, current

    def switch_sheet(self, sheet):
        if self._book is None:
            raise ValueError("当前数据没有工作表。")
        frame, sheets, current = _read_file("workbook.xlsx", self._book, sheet)
        self.set_frame(frame, self.name, source_id=self.source_id, sheets=sheets, sheet=current,
                       book=self._book)
        return {}

    def clear_second(self):
        self.secondary_id = None
        self.df2, self.name2 = None, ""
        self._clear()
        return {}

    def apply(self):
        if not self._meta.get("canApply"):
            raise ValueError("请先运行可以生成数据表的代码。")
        self._history = self._history[-19:] + [self.df]
        self.df = self._result
        self._clear()
        return {}

    def result_frame(self, preview_id):
        """Use the full last result only if it is still the one shown in the window."""
        if not preview_id or self._meta.get("previewId") != preview_id:
            raise ValueError("预览已变化，请重新运行后再保存。")
        if not self._meta.get("canApply") or self._result is None:
            raise ValueError("当前结果不是可保存的表格。")
        return self._result

    def undo(self):
        if not self._history:
            raise ValueError("没有可撤销的操作。")
        self.df = self._history[-1]
        self._history = self._history[:-1]
        self._clear()
        return {}

    def reset(self):
        self.df = self._original
        self._history = []
        self._clear()
        return {}

    def run(self, code: str):
        started = time.perf_counter()
        env = {"__name__": "__main__", "pd": pd, "np": np, "plt": plt,
               "df": _copy(self.df), "df2": _copy(self.df2) if self.df2 is not None else None}
        log = io.StringIO()
        plt.close("all")
        try:
            with redirect_stdout(log), redirect_stderr(log), warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("default")
                warnings.filterwarnings("ignore", message="FigureCanvasAgg is non-interactive.*",
                                        category=UserWarning)
                value = _execute(code, env)
                result, applicable = _to_frame(value, env.get("df", self.df))
                if not isinstance(result, pd.DataFrame):
                    result, applicable = _to_frame(result, self.df)
                images = _render_figures(value)
                for warning in caught:
                    print(warnings.formatwarning(warning.message, warning.category, warning.filename,
                                                 warning.lineno, line=warning.line), end="")
        finally:
            plt.close("all")
        ms = round((time.perf_counter() - started) * 1000, 2)
        preview = result.iloc[:min(2000, max(1, 100_000 // max(1, len(result.columns))))]
        for axis in (result.index, result.columns):
            if isinstance(axis, pd.CategoricalIndex):
                _check_categories(axis)
        for j, dtype in enumerate(result.dtypes):
            if isinstance(dtype, pd.CategoricalDtype):
                _check_categories(result.iloc[:, j].array)
        names = _unique_labels(result.columns)
        columns = [{"name": name, "type": str(dtype), "numeric": _numeric(dtype)}
                   for name, dtype in zip(names, result.dtypes)]
        meta = {
            "previewId": secrets.token_urlsafe(16),
            "columns": columns,
            "total": len(result),
            "indexName": " / ".join(str(n) for n in result.index.names if n is not None) or "索引",
            "indexNumeric": _numeric(result.index.dtype),
            "hasIndex": _has_index(result),
            "chartRows": _rows(preview),
            "chartIndex": [_cell(x) for x in preview.index],
            "text": log.getvalue()[:100_000],
            "images": images,
            "canApply": applicable,
            "ms": ms,
        }
        self._result, self._meta = result, meta
        return self.page(0, 100)

    def page(self, offset: int = 0, limit: int = 100):
        if self._result is None:
            raise ValueError("请先运行代码。")
        if offset < 0 or limit < 1:
            raise ValueError("起始位置不能为负，每页至少 1 行。")
        part = self._result.iloc[offset:offset + limit]
        if offset + len(part) <= len(self._meta["chartRows"]):
            rows = self._meta["chartRows"][offset:offset + limit]
            index = self._meta["chartIndex"][offset:offset + limit]
        else:
            rows, index = _rows(part), [_cell(x) for x in part.index]
        return {**self._meta, "offset": int(offset), "rows": rows, "index": index}

    def export(self, format: str) -> bytes:
        if self._result is None:
            raise ValueError("请先运行代码。")
        frame = _for_export(self._result)
        fmt = format.lower().lstrip(".")
        if fmt in {"csv", "tsv"}:
            return frame.to_csv(index=False, sep="\t" if fmt == "tsv" else ",").encode("utf-8-sig")
        if fmt == "json":
            return frame.to_json(orient="records", date_format="iso", date_unit="ns",
                                 force_ascii=False, double_precision=15, default_handler=str).encode()
        if fmt == "parquet":
            return frame.to_parquet(index=False)
        if fmt == "xlsx":
            for name, dtype in frame.dtypes.items():
                if isinstance(dtype, pd.DatetimeTZDtype):
                    frame[name] = frame[name].astype(str)
                if pd.api.types.is_integer_dtype(dtype) and (
                        (frame[name] >= 10**15) | (frame[name] <= -(10**15))).any():
                    frame[name] = frame[name].astype("string")
            stream = io.BytesIO()
            with pd.ExcelWriter(stream, engine="openpyxl") as writer:
                frame.to_excel(writer, index=False, sheet_name="结果")
                for row in writer.sheets["结果"].iter_rows():
                    for cell in row:
                        if cell.data_type == "f":
                            cell.data_type = "s"
            return stream.getvalue()
        raise ValueError("请选择 CSV、TSV、JSON、Parquet 或 XLSX 格式。")
