"""Editable, schema-aware pandas recipes. Values are Python literals, not HTML."""

from datetime import date, datetime

import numpy as np
import pandas as pd
from pandas.api import types


def recipes(df, df2=None):
    """Build one-click recipes with defaults derived from current data."""
    menu = _Menu(df, df2)
    menu.preview()
    if menu.cols:
        menu.filter()
        menu.clean()
        menu.columns()
        if menu.nums:
            menu.math()
        menu.stats()
        menu.groups()
        menu.joins()
        menu.reshape()
        menu.time()
        menu.strings()
        if menu.nums:
            menu.window()
    return menu.items


def _literal(value):
    """Only built-in literals and explicit conversions may enter generated code."""
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return f"pd.Timestamp({str(value)!r})"
    if isinstance(value, np.generic):
        value = value.item()
    if type(value) is float and not np.isfinite(value):
        return f"float({str(value)!r})"
    if type(value) in (str, int, bool, float, type(None)):
        return repr(value)
    return repr(str(value))


def _field(key, label, value):
    return dict(key=key, label=label, value=_literal(value))


def _select(key, label, pairs, default=None):
    options = [dict(label=str(name), value=_literal(value)) for name, value in pairs]
    value = _literal(default) if default is not None else options[0]["value"]
    return dict(key=key, label=label, value=value, options=options)


def _flag(key, label, yes, no, default=True):
    return _select(key, label, [(yes, True), (no, False)], default)


def _unique(name, labels):
    while name in labels:
        name += "_"
    return name


def _schema(frame, variable):
    """Avoid ambiguous column lookups and keep every transformation visible."""
    prelude = ""
    if not frame.columns.is_unique or any(
        type(c) not in (str, int) or not str(c).strip() for c in frame.columns
    ):
        frame = frame.copy(deep=False)
        frame.columns = [f"{i + 1} · {c}" for i, c in enumerate(frame.columns)]
        prelude += (
            f"{variable} = {variable}.copy(deep=False)\n"
            f"{variable}.columns = [f'{{i + 1}} · {{c}}' for i, c in enumerate({variable}.columns)]\n"
        )
    if any(label in frame.columns for label in frame.index.names if label is not None):
        prelude += f"{variable} = {variable}.rename_axis([None] * {variable}.index.nlevels)\n"
    # JSON columns containing arrays or records cannot be sorted or hashed.
    nested = [c for c, dtype in frame.dtypes.items()
              if types.is_object_dtype(dtype) and any(
                  isinstance(v, (list, dict, set, np.ndarray)) for v in frame[c].head(1024)
              )]
    if nested:
        frame = frame.head(2048).copy(deep=False)
        for c in nested:
            frame[c] = frame[c].astype("string")
        prelude += f"for field in {nested!r}:\n    {variable}[field] = {variable}[field].astype('string')\n"
    return frame, prelude


class _Menu:
    def __init__(self, df, df2):
        self.df, self.prelude = _schema(df, "df")
        self.df2, self.extra = _schema(df2, "df2") if df2 is not None else (None, "")
        self.items = []
        self.cols = list(self.df.columns)
        self.arrow = any(isinstance(dtype, pd.ArrowDtype) for dtype in self.df.dtypes)
        # select_dtypes("number") also matches elapsed times, which do not
        # implement higher moments such as kurtosis.
        self.numeric = "df.select_dtypes(include='number', exclude='timedelta')"
        self.nums, self.texts, self.dates = [], [], []
        for c, dtype in self.df.dtypes.items():
            if types.is_datetime64_any_dtype(dtype):
                self.dates.append(c)
            elif types.is_numeric_dtype(dtype) and not (
                types.is_bool_dtype(dtype) or types.is_complex_dtype(dtype)
            ):
                self.nums.append(c)
            elif types.is_string_dtype(dtype) or isinstance(dtype, pd.CategoricalDtype):
                self.texts.append(c)
        # CSV dates commonly arrive as strings. Recognise them before choosing a group key.
        for c in self.texts:
            sample = self.df[c].head(32).dropna().astype(str)
            if len(sample) and sample.str.match(r"^\d{4}[-/.]\d{1,2}([-/.\s]|$)").mean() > .8:
                self.dates.append(c)
        cats = [c for c in self.texts if c not in self.dates]
        cats.sort(key=lambda c: self.df[c].head(512).astype(str).nunique())
        self.number = next((c for c in self.nums if c in ("销售额", "金额", "收入")),
                           self.nums[0] if self.nums else None)
        self.by = next((c for c in cats if c in ("地区", "区域", "类别")),
                       (cats or self.texts or self.dates or self.cols or [None])[0])
        if self.by == self.number and len(self.cols) > 1:
            self.by = next(c for c in self.cols if c != self.number)
        self.other = next((c for c in cats + self.cols if c != self.by), self.by)
        self.x = self.col("列", "col", self.by) if self.cols else None
        self.g = self.col("分组列", "by", self.by) if self.cols else None
        self.v = self.num() if self.nums else None
        self.asc = _flag("asc", "顺序", "升序", "降序", False)
        self.n = _field("n", "行数", min(10, max(len(df), 1)))

    def col(self, label, key="col", default=None, cols=None):
        cols = self.cols if cols is None else cols
        return _select(key, label, [(c, c) for c in cols], default)

    def num(self, label="数值列", key="col", default=None):
        return self.col(label, key, self.number if default is None else default, self.nums)

    def add(self, uid, name, api, desc, code, *params, chart="table"):
        prefix = self.prelude + (self.extra if "df2" in code else "")
        self.items.append(dict(id=uid, name=name, group=self.group, api=api, desc=desc,
                               code=prefix + code, params=list(params), chart=chart))

    def first(self, c, fallback=""):
        values = self.df[c].head(1024).dropna()
        return values.iloc[0] if len(values) else fallback

    def preview(self):
        self.group = "数据查看"
        add = self.add
        add("head", "查看前几行", "head", "从表头开始查看指定行数。", "result = df.head({{n}})", self.n)
        add("tail", "查看后几行", "tail", "查看表格末尾的记录。", "result = df.tail({{n}})", self.n)
        add("sample", "随机抽样", "sample", "固定种子便于重现，每行最多抽取一次。",
            "result = df.sample(n=min({{n}}, len(df)), random_state={{seed}})",
            self.n, _field("seed", "随机种子", 42))
        add("slice", "按位置切片", "iloc", "从 0 开始，包含起点，不包含终点。",
            "result = df.iloc[{{start}}:{{stop}}:{{step}}]",
            _field("start", "起点", 0), _field("stop", "终点", 20), _field("step", "步长", 2))
        add("shape", "数据规模", "shape", "查看行列数与内存占用。",
            "rows, cols = df.shape\n"
            "size = df.memory_usage(deep=True).sum() / 1024**2\n"
            "result = pd.DataFrame([{'行数': rows, '列数': cols, '内存 (MB)': round(size, 3)}])")
        add("types", "字段概览", "dtypes", "显示每一列的类型、非空数及缺失率。",
            "result = pd.DataFrame({\n"
            "    '类型': df.dtypes.astype(str), '非空数': df.count(),\n"
            "    '缺失率 (%)': (df.isna().mean() * 100).round(2)\n"
            "}).rename_axis('字段').reset_index()")
        add("memory", "列内存占用", "memory_usage", "估算每列实际内存占用，单位为 KiB。",
            "size = df.memory_usage(index=False, deep=True) / 1024\n"
            "result = size.round(2).rename_axis('字段').reset_index(name='内存 (KiB)')", chart="bar")
        if not self.cols:
            return
        add("describe", "描述性统计", "describe", "同时查看数值、文本和日期字段的概况。",
            "result = df.describe(include='all').T")
        add("nunique", "不同值数量", "nunique", "逐列统计不同值的个数。",
            "counts = df.nunique(dropna={{na}})\n"
            "result = counts.rename_axis('字段').reset_index(name='不同值数')",
            _flag("na", "缺失值", "忽略", "计入"), chart="bar")
        add("unique", "列出不同值", "unique", "按首次出现的顺序展示不重复的值。",
            "result = pd.DataFrame({ {{col}}: df[{{col}}].unique() })", self.x)
        add("freq", "频数分布", "value_counts", "按出现次数或占比排列各取值。",
            "counts = df[{{col}}].value_counts(normalize={{norm}}, dropna=False)\n"
            "result = counts.rename_axis('取值').reset_index(name='占比' if {{norm}} else '次数')",
            self.x, _flag("norm", "统计量", "占比", "次数", False), chart="bar")

    def filter(self):
        self.group = "筛选排序"
        add = self.add
        order = self.col("排序列", default=self.number if self.nums else self.by)
        add("sort", "按列排序", "sort_values", "按一个字段重新排列，保留原始索引。",
            "result = df.sort_values({{col}}, ascending={{asc}}, na_position={{na}})",
            order, self.asc, _select("na", "缺失值", [("放在末尾", "last"), ("放在开头", "first")]))
        add("sort_index", "按索引排序", "sort_index", "按行索引排序。",
            "result = df.sort_index(ascending={{asc}})", _flag("asc", "顺序", "升序", "降序"))
        add("reverse", "倒序排列", "iloc", "反转当前行的先后顺序。", "result = df.iloc[::-1]")
        add("eq", "等值筛选", "loc", "保留等于或不等于指定值的行。",
            "result = df.loc[df[{{col}}] {{op}} {{val}}]", self.x,
            dict(key="op", label="条件", value="==", options=[
                dict(label="等于", value="=="), dict(label="不等于", value="!=")]),
            _field("val", "目标值", self.first(self.by)))
        add("isin", "匹配多个值", "isin", "使用 Python 列表指定可选值。",
            "result = df.loc[df[{{col}}].isin({{values}})]", self.x,
            dict(key="values", label="候选值", value="[" + ", ".join(
                _literal(v) for v in self.df[self.by].head(128).dropna().drop_duplicates().head(2)
            ) + "]"))
        add("nonnull", "按空值筛选", "isna", "查看指定列为空或非空的记录。",
            "result = df.loc[df[{{col}}].isna() == {{missing}}]", self.x,
            _flag("missing", "保留", "缺失值", "非空值"))
        if self.nums:
            val = pd.to_numeric(self.df[self.number].head(2048), errors="coerce").dropna()
            val = val[np.isfinite(val)]
            low, mid, high = val.quantile([.25, .5, .75]).tolist() if len(val) else [0, 0, 1]
            add("greater", "阈值筛选", "ge", "保留不低于指定数值的行，默认阈值来自前 2048 行的中位数。",
                "result = df.loc[df[{{col}}] >= {{limit}}]", self.v, _field("limit", "最低值", mid))
            add("between", "区间筛选", "between", "保留在上下界之间的记录，包含边界。",
                "result = df.loc[df[{{col}}].between({{lo}}, {{hi}})]", self.v,
                _field("lo", "下界", low), _field("hi", "上界", high))
            for uid, name in [("nlargest", "最大 N 行"), ("nsmallest", "最小 N 行")]:
                add(uid, name, uid, "按数值列选取指定数量的记录。",
                    "result = df." + uid + "({{n}}, columns={{col}})", self.v, self.n)
            add("above_avg", "高于平均值", "mean", "保留数值高于全列平均值的行。",
                "result = df.loc[df[{{col}}] > df[{{col}}].mean()]", self.v)

    def clean(self):
        self.group = "数据清洗"
        add = self.add
        add("missing", "缺失值统计", "isna", "逐列计算缺失值数量。",
            "result = df.isna().sum().rename_axis('字段').reset_index(name='缺失数')", chart="bar")
        add("dropna", "删除空值行", "dropna", "根据整行的缺失情况剔除记录。",
            "result = df.dropna(how={{how}})", _select("how", "删除条件", [("任一列缺失", "any"), ("整行为空", "all")]))
        add("dropna_col", "删除空值列", "dropna", "保留达到最少非空记录数的列。",
            "result = df.dropna(axis=1, thresh={{min}})", _field("min", "最少非空数", 1))
        add("dropna_subset", "指定列去空", "dropna", "仅检查所选列是否缺失。",
            "result = df.dropna(subset=[{{col}}])", self.x)
        for method, name, how in [("ffill", "向前填充", "上一条"), ("bfill", "向后填充", "下一条")]:
            add(method, name, method, f"用{how}有效记录填补缺失值，None 表示不限连续填充数。",
                "result = df." + method + "(limit={{limit}})", _field("limit", "连续上限", None))
        add("duplicates", "查找重复行", "duplicated", "列出整行存在重复的所有记录，包含首次出现的行。",
            "result = df.loc[df.duplicated(keep=False)]")
        keep = _select("keep", "重复项", [("保留第一条", "first"), ("保留最后一条", "last"), ("全部删除", False)])
        add("dedup", "删除重复行", "drop_duplicates", "根据整行所有字段去重。",
            "result = df.drop_duplicates(keep={{keep}})", keep)
        add("dedup_col", "按列去重", "drop_duplicates", "按指定列的取值去重。",
            "result = df.drop_duplicates(subset=[{{col}}], keep={{keep}})", self.x, keep)
        add("replace", "替换指定值", "replace", "在所选列中精确替换，None 可将目标值设为空值。",
            "result = df.copy()\nresult[{{col}}] = df[{{col}}].replace({{old}}, {{new}})",
            self.x, _field("old", "原值", self.first(self.by)), _field("new", "新值", None))
        add("convert", "推断可空类型", "convert_dtypes", "为含有缺失值的字段推断可空类型。",
            "result = df.convert_dtypes(dtype_backend='pyarrow')" if self.arrow else "result = df.convert_dtypes()")
        if self.nums:
            add("fillna", "填充固定值", "fillna", "用指定常数补齐数值列。",
                "result = df.copy()\nresult[{{col}}] = df[{{col}}].fillna({{value}})",
                self.v, _field("value", "填充值", 0))
            add("fill_stat", "按统计量填充", "fillna", "用均值、中位数等补齐缺失值，结果转为浮点数。",
                "values = df[{{col}}].astype(float)\nresult = df.copy()\n"
                "result[{{col}}] = values.fillna(values.agg({{agg}}))", self.v,
                _select("agg", "填充方式", [("中位数", "median"), ("平均数", "mean"), ("最小值", "min"), ("最大值", "max")]))
            add("interpolate", "线性插值", "interpolate", "按行顺序在相邻有效数据间线性插值。",
                "result = df.copy()\nresult[{{col}}] = df[{{col}}].astype(float).interpolate(limit_direction={{how}})",
                self.v, _select("how", "方向", [("双向", "both"), ("向前", "forward"), ("向后", "backward")]))
            add("outlier", "识别异常值", "quantile", "按四分位距筛选上下界之外的记录。",
                "s = df[{{col}}].astype(float)\nq1, q3 = s.quantile([0.25, 0.75])\n"
                "span = {{k}} * (q3 - q1)\nresult = df.loc[(s < q1 - span) | (s > q3 + span)]",
                self.v, _field("k", "倍数", 1.5))

    def columns(self):
        self.group = "列与索引"
        add = self.add
        add("pick", "选取单列", "loc", "保留一个字段及原索引。", "result = df[[{{col}}]]", self.x)
        add("pick_many", "选取多列", "loc", "使用列名列表自由选择列与排列顺序。",
            "result = df.loc[:, {{cols}}]", dict(key="cols", label="列名列表", value=repr(self.cols[:3])))
        add("filter_cols", "模糊匹配列名", "filter", "选出列名包含指定文字的字段。",
            "result = df.filter(like={{like}}, axis=1)", _field("like", "关键词", str(self.by)[:1]))
        add("select_types", "按类型选列", "select_dtypes", "选择指定数据类型的所有字段。",
            "result = df.select_dtypes(include={{kind}})",
            _select("kind", "字段类型", [("数值", "number"), ("文本", "str"), ("日期", "datetime"),
                                       ("分类", "category"), ("布尔", "bool")],
                    "number" if self.nums else ("datetime" if self.dates else "str")))
        add("drop_col", "移除列", "drop", "去掉一个字段，保留其他列。", "result = df.drop(columns=[{{col}}])", self.x)
        add("rename", "重命名列", "rename", "修改指定字段的名称。",
            "result = df.rename(columns={ {{col}}: {{new}} })",
            self.x, _field("new", "新列名", _unique(f"{self.by}_新", self.cols)))
        add("prefix", "添加列名前缀", "add_prefix", "统一在所有字段名前增加前缀。",
            "result = df.add_prefix({{pre}})", _field("pre", "前缀", "原始_"))
        add("suffix", "添加列名后缀", "add_suffix", "统一在所有字段名后增加后缀。",
            "result = df.add_suffix({{suf}})", _field("suf", "后缀", "_副本"))
        add("astype", "转换字段类型", "astype", "可选文本、分类、浮点或整数。无法转换时请先清洗数据。",
            "result = df.astype({ {{col}}: {{dtype}} })", self.x,
            _select("dtype", "目标类型", [("文本", "string"), ("分类", "category"),
                                          ("浮点", "float64"), ("可空整数", "Int64")]))
        add("numeric", "转换为数值", "to_numeric", "无法解析的内容设为缺失值。",
            "result = df.copy()\nresult[{{col}}] = pd.to_numeric(df[{{col}}], errors='coerce')",
            self.col("字段", default=self.number if self.nums else self.by))
        add("set_index", "设置索引", "set_index", "让指定列成为行索引。",
            "result = df.set_index({{col}}, drop={{drop}})", self.x, _flag("drop", "原列", "移除", "保留"))
        add("reset_index", "重置索引", "reset_index", "恢复从 0 开始的整数索引。",
            "result = df.reset_index(drop={{drop}})", _flag("drop", "原索引", "移除", "保留为列"))
        add("factorize", "类别编号", "factorize", "按首次出现顺序编码，缺失值记为 -1。",
            "result = df.copy()\nresult[{{new}}] = pd.factorize(df[{{col}}])[0]",
            self.x, _field("new", "新列名", _unique("类别编号", self.cols)))

    def math(self):
        self.group = "数值计算"
        add = self.add
        nd = _field("digits", "小数位", 2)
        add("round", "保留小数位", "round", "对所有数值列进行四舍六入，正好一半时取偶数。",
            "nums = " + self.numeric + "\nresult = df.copy()\nresult[nums.columns] = nums.round({{digits}})", nd)
        add("scale", "按倍数换算", "mul", "指定倍率生成换算后的数值列。",
            "result = df.copy()\nresult[{{new}}] = df[{{col}}].mul({{k}})",
            self.v, _field("k", "倍率", .01), _field("new", "新列名", _unique("换算值", self.cols)))
        if len(self.nums) >= 2:
            x = self.num("左列", "x")
            y = self.num("右列", "y", next(c for c in self.nums if c != self.number))
            for uid, name, short in [("sub", "两列相减", "差额"), ("add", "两列相加", "合计"),
                                     ("mul", "两列相乘", "乘积"), ("div", "两列相除", "比值")]:
                rhs = "b.mask(b == 0)" if uid == "div" else "b"
                add("calc_" + uid, name, uid, "计算左列和右列的" + short + "并写入新列。" +
                    ("除数为 0 时留空。" if uid == "div" else ""),
                    "a, b = df[{{x}}].astype(float), df[{{y}}].astype(float)\nresult = df.copy()\n"
                    "result[{{new}}] = a." + uid + "(" + rhs + ")", x, y, _field("new", "新列名", _unique(short, self.cols)))
        add("clip", "限定数值范围", "clip", "低于下界或高于上界的值替换为相应边界，None 表示不限。",
            "result = df.copy()\nresult[{{col}}] = df[{{col}}].clip(lower={{lo}}, upper={{hi}})",
            self.v, _field("lo", "下界", 0), _field("hi", "上界", None))
        add("rank", "数值排名", "rank", "按数值大小计算名次，支持不同的并列规则。",
            "result = df.copy()\nresult[{{new}}] = df[{{col}}].rank(method={{how}}, ascending={{asc}})",
            self.v, _select("how", "并列", [("连续名次", "dense"), ("平均名次", "average"),
                                           ("最小名次", "min"), ("按顺序", "first")]),
            self.asc, _field("new", "新列名", _unique("排名", self.cols)))
        for uid, name, api, expr, desc in [
            ("abs", "取绝对值", "abs", "s.abs()", "将负数转为对应的正数。"),
            ("share", "计算总量占比", "sum", "s / s.sum() if s.sum() != 0 else np.nan", "每行除以全列总和，总和为零时留空。"),
            ("normalize", "归一化", "min / max", "(s - s.min()) / (s.max() - s.min())", "将最小值至最大值映射到 0 至 1。"),
            ("zscore", "标准化", "std", "(s - s.mean()) / s.std()", "以样本标准差为单位表示与均值的偏差。"),
        ]:
            add(uid, name, api, desc, "s = df[{{col}}].astype(float)\nresult = df.copy()\nresult[{{new}}] = " + expr,
                self.v, _field("new", "新列名", _unique(name, self.cols)))
        if np.isfinite(self.df[self.number].head(1024).astype(float)).any():
            for uid, name, arg, desc in [("cut", "等宽分箱", "bins", "按相同区间宽度"),
                                         ("qcut", "等频分箱", "q", "按分位数")]:
                add(uid, name, uid, desc + "分组并统计每段的频数，忽略无穷值。",
                    "s = df[{{col}}].astype(float).replace([np.inf, -np.inf], np.nan)\n"
                    "parts = pd." + uid + "(s, " + arg + "={{n}}, duplicates='drop')\n"
                    "counts = parts.value_counts(sort=False)\n"
                    "result = counts.rename_axis('区间').reset_index(name='频数')",
                    self.v, _field("n", "分箱数", 5), chart="bar")

    def stats(self):
        self.group = "统计分析"
        add = self.add
        add("mode", "众数", "mode", "列出字段中出现次数最多的值，可能有多个。",
            "result = df[{{col}}].mode().to_frame()", self.x)
        if not self.nums:
            return
        for method, name in [
            ("sum", "求和"), ("mean", "平均值"), ("median", "中位数"),
            ("min", "最小值"), ("max", "最大值"), ("std", "样本标准差"),
            ("var", "样本方差"), ("skew", "偏度"), ("kurt", "峰度"),
        ]:
            source = self.numeric + (".astype(float)" if self.arrow and method in ("skew", "kurt") else "")
            add("stat_" + method, name, method, f"逐列计算数值字段的{name}，跳过缺失值。",
                "stats = " + source + "." + method + "()\n"
                "result = stats.rename_axis('字段').reset_index(name=" + repr(name) + ")", chart="bar")
        add("quantile", "分位数", "quantile", "按 0 到 1 之间的分位点计算各列对应值。",
            "result = " + self.numeric + ".quantile({{q}})",
            dict(key="q", label="分位点列表", value="[0.25, 0.5, 0.75]"))
        add("hist", "直方图", "hist", "查看指定数值列的分布。",
            "result = df[[{{col}}]].dropna()", self.v, chart="hist")
        if len(self.nums) >= 2:
            add("corr", "相关系数矩阵", "corr", "计算数值列两两之间的相关程度。",
                "result = df.corr(method={{method}}, numeric_only=True)",
                _select("method", "算法", [("Pearson", "pearson"), ("Spearman", "spearman"), ("Kendall", "kendall")]))
            add("cov", "协方差矩阵", "cov", "计算数值列两两之间的协方差。",
                "result = " + self.numeric + ".cov()")
            add("scatter", "双变量散点图", "dropna", "比较两个数值字段，去掉任一为空的记录。",
                "result = df[[{{x}}, {{y}}]].dropna()", self.num("横轴", "x"),
                self.num("纵轴", "y", next(c for c in self.nums if c != self.number)), chart="scatter")
            add("row_total", "每行合计", "sum", "将同一行中的数值字段相加，全部为空时留空。",
                "result = df.copy()\nresult[{{new}}] = df.sum(axis=1, numeric_only=True, min_count=1)",
                _field("new", "新列名", _unique("行合计", self.cols)))

    def groups(self):
        self.group = "分组聚合"
        add = self.add
        if self.nums:
            for method, name in [("sum", "求和"), ("mean", "均值"), ("median", "中位数"),
                                 ("max", "最大值"), ("min", "最小值"), ("std", "标准差")]:
                if self.by == self.number:
                    name_out = _unique("统计值", self.cols)
                    expr = "\n    .agg(" + name_out + "=({{col}}, '" + method + "'))"
                    stat = repr(name_out)
                else:
                    expr = "[{{col}}]\n    ." + method + "()"
                    stat = "{{col}}"
                add("group_" + method, "分组" + name, "groupby." + method,
                    "按指定字段分组，计算各组的" + ("合计" if method == "sum" else name) + "并排序。",
                    "result = (\n    df.groupby({{by}}, as_index=False)" + expr +
                    "\n    .sort_values(" + stat + ", ascending={{asc}}, ignore_index=True)\n    .round(2)\n)",
                    self.g, self.v, self.asc, chart="bar")
        add("group_size", "分组计数", "groupby.size", "统计每组记录数，空值也单独分组。",
            "counts = df.groupby({{by}}, dropna=False).size().sort_values(ascending={{asc}})\n"
            "result = counts.reset_index(name=" + repr(_unique("记录数", self.cols)) + ")",
            self.g, self.asc, chart="bar")
        add("group_seq", "组内编号", "cumcount", "为每组按原顺序独立编号，从 1 开始。",
            "result = df.copy()\nresult[{{new}}] = df.groupby({{by}}, dropna=False).cumcount() + 1",
            self.g, _field("new", "新列名", _unique("组内序号", self.cols)))
        add("group_head", "每组前 N 行", "groupby.head", "按原顺序分别截取每组开头的记录。",
            "result = df.groupby({{by}}, dropna=False).head({{n}})", self.g, _field("n", "每组行数", 3))
        if len(self.cols) >= 2:
            add("group_unique", "分组去重计数", "groupby.nunique", "统计每组内另一个字段的不同取值数。",
                "counts = df.groupby({{by}})[{{col}}].nunique()\n"
                "result = counts.reset_index(name=" + repr(_unique("不同值数", self.cols)) + ")",
                self.g, self.col("统计列", default=self.other), chart="bar")
        if self.nums:
            add("group_agg", "分组多指标", "groupby.agg", "一次计算每组的数量、总和、均值和极值。",
                "result = (\n    df.groupby({{by}})[{{col}}]\n"
                "    .agg(['count', 'sum', 'mean', 'min', 'max'])\n    .round(2)\n)", self.g, self.v)
            add("group_share", "组内占比", "transform", "将每条记录除以对应分组的合计，合计为零时留空。",
                "total = df.groupby({{by}})[{{col}}].transform('sum')\n"
                "result = df.copy()\nresult[{{new}}] = df[{{col}}] / total.mask(total == 0)",
                self.g, self.v, _field("new", "新列名", _unique("组内占比", self.cols)))
            add("group_rank", "组内排名", "groupby.rank", "按数值在所属组内计算连续名次。",
                "result = df.copy()\nresult[{{new}}] = df.groupby({{by}})[{{col}}].rank(method='dense', ascending={{asc}})",
                self.g, self.v, self.asc, _field("new", "新列名", _unique("组内排名", self.cols)))
            add("group_top", "每组最大 N 行", "groupby.head", "先按数值排序，再取每组最大的若干条记录。",
                "ordered = df.sort_values({{col}}, ascending=False)\n"
                "result = ordered.groupby({{by}}).head({{n}})", self.g, self.v, _field("n", "每组行数", 3))
            add("group_cumsum", "组内累计求和", "groupby.cumsum", "按当前行顺序为各组分别计算累计值。",
                "result = df.copy()\nresult[{{new}}] = df.groupby({{by}})[{{col}}].cumsum()",
                self.g, self.v, _field("new", "新列名", _unique("累计值", self.cols)))

    def joins(self):
        self.group = "合并拼接"
        add = self.add
        how = _select("how", "连接方式", [("左连接", "left"), ("内连接", "inner"),
                                        ("外连接", "outer"), ("右连接", "right")])
        loaded = self.df2 is not None and len(self.df2.columns)
        if loaded:
            names = list(self.df2.columns)
            shared = set(self.cols) & set(names)
            suffix = "_副表"
            while any(f"{key}{suffix}" in self.cols + names for key in shared):
                suffix += "_"
            left = next((c for c in [self.by] + self.cols if c in names), self.by)
            right = left if left in names else names[0]
            keys = self.col("主表键", "left", left), self.col("副表键", "right", right, names)
            # Keep the original join keys intact, even when their dtypes differ.
            join_key = _unique("匹配键", self.cols + names)
            prep = (
                "a, b = df.copy(), df2.copy()\n"
                f"a[{join_key!r}] = a[" + "{{left}}].astype('string')\n"
                f"b[{join_key!r}] = b[" + "{{right}}].astype('string')\n"
                f"b = b.drop_duplicates({join_key!r})\n"
            )
            add("merge", "按键关联", "merge", "将两表键转为文本，副表每键保留首行，避免多对多扩增。",
                prep + f"result = a.merge(b, on={join_key!r}, how=" + "{{how}}, suffixes=('', " + repr(suffix) + "))\n"
                f"result = result.drop(columns={join_key!r})", *keys, how)
            add("anti", "查找未匹配行", "isin", "按文本键比较，保留在副表中未出现的主表记录。",
                "keys = df2[{{right}}].astype('string')\n"
                "result = df.loc[~df[{{left}}].astype('string').isin(keys)]", *keys)
            add("join", "按索引关联", "join", "以行索引关联两表，副表重复索引仅保留第一行。",
                "other = df2.loc[~df2.index.duplicated()]\n"
                "result = df.join(other, how={{how}}, rsuffix=" + repr(suffix) + ")", how)
            vert, horiz = "[df, df2]", "[df.reset_index(drop=True), df2.reset_index(drop=True)]"
        else:
            count = _unique("分组行数", self.cols)
            cast = ("df = df.astype({ {{by}}: 'string' })\n"
                    if types.is_object_dtype(self.df[self.by]) else "")
            add("merge", "按键关联", "merge", "当前以分组计数表作为副表，导入副表后可选择两个关联键。",
                cast + "sizes = df.groupby({{by}}, dropna=False).size()\n"
                f"other = sizes.reset_index(name={count!r})\n"
                "result = df.merge(other, on={{by}}, how={{how}})", self.g, how)
            add("join", "按索引关联", "join", "当前用分组结果演示按索引关联，导入副表后可关联两张表。",
                cast + "counts = df.groupby({{by}}, dropna=False).size()\n"
                f"result = df.join(counts.rename({count!r}), on=" + "{{by}}, how={{how}})", self.g, how)
            vert, horiz = "[df.head(5), df.tail(5)]", "[df.iloc[:, :1], df.iloc[:, 1:]]"
        add("concat_rows", "纵向拼接", "concat",
            "按列名对齐，将副表追加到主表下方。" if loaded else "用前 5 行和后 5 行演示，导入副表后将两张表上下拼接。",
            f"result = pd.concat({vert}, ignore_index=" + "{{ignore}})",
            _flag("ignore", "索引", "重新编号", "保留原值"))
        add("concat_cols", "横向拼接", "concat",
            "按行位置并排连接主表与副表。" if loaded else "用首列和其他列演示，导入副表后将两张表并排拼接。",
            f"result = pd.concat({horiz}, axis=1)")

    def reshape(self):
        self.group = "透视重塑"
        add = self.add
        add("transpose", "行列转置", "transpose", "使每一列变成一行，原索引变成表头。",
            "result = df.transpose()")
        add("stack", "列堆叠到行", "stack", "将列名移入行索引的最后一级。",
            "result = df.stack().to_frame('值')")
        add("explode", "拆分为多行", "explode", "按分隔符拆分文本，一个片段展开为一行。",
            "result = df.copy()\nresult[{{col}}] = df[{{col}}].astype('string').str.split({{sep}}, regex=False)\n"
            "result = result.explode({{col}}, ignore_index=True)", self.x, _field("sep", "分隔符", ","))
        if len(self.cols) < 2:
            return
        var, value = _unique("字段", self.cols), _unique("取值", self.cols)
        add("melt", "宽表转长表", "melt", "保留标识列，将其余列转成字段和值两列。",
            "result = df.melt(id_vars=[{{col}}], " + f"var_name={var!r}, value_name={value!r})", self.x)
        # Avoid accidentally materialising a huge, sparse cross-product of identifiers.
        top = _field("n", "各轴最多类别", 30)
        row, col = self.col("行", "row", self.by), self.col("列", "axis", self.other)
        subset = ("rows = df[{{row}}].value_counts().head({{n}}).index\n"
                  "cols = df[{{axis}}].value_counts().head({{n}}).index\n"
                  "part = df.loc[df[{{row}}].isin(rows) & df[{{axis}}].isin(cols)].reset_index(drop=True)\n")
        add("crosstab", "交叉频数表", "crosstab", "按两个字段交叉计数，各轴保留最常见的类别。",
            subset + "result = pd.crosstab(part[{{row}}], part[{{axis}}])", row, col, top)
        if self.nums and len(self.cols) >= 3:
            keys = [c for c in self.cols if c != self.number]
            other = self.other if self.other in keys else next(c for c in keys if c != self.by)
            add("pivot", "数据透视表", "pivot_table", "按行列维度聚合数值，各轴保留最常见的类别。",
                subset + "result = part.pivot_table(\n    index={{row}}, columns={{axis}},\n"
                "    values={{col}}, aggfunc={{agg}}, fill_value=0\n)",
                row, self.col("列", "axis", other), self.v,
                _select("agg", "聚合方式", [("求和", "sum"), ("平均", "mean"), ("计数", "count"), ("最大", "max")]), top)

    def time(self):
        self.group = "时间序列"
        add = self.add
        date_col = self.col("日期列", "date", self.dates[0] if self.dates else self.by)
        parse = "dates = pd.to_datetime(df[{{date}}], format='mixed', errors='coerce')\n"
        if self.dates and self.dates[0] in self.texts:
            try:
                pd.to_datetime(self.df[self.dates[0]].head(2048), format="mixed", errors="coerce")
            except ValueError:
                parse = "dates = pd.to_datetime(df[{{date}}], format='mixed', errors='coerce', utc=True)\n"
        add("datetime", "解析日期", "to_datetime", "将指定列解析为时间，解析失败的值记为 NaT。",
            parse + "result = df.copy()\nresult[{{date}}] = dates", date_col)
        if not self.dates:
            return
        add("date_fmt", "格式化日期", "strftime", "按格式将日期转换为文本。",
            parse + "result = df.copy()\nresult[{{date}}] = dates.dt.strftime({{fmt}})",
            date_col, _field("fmt", "格式", "%Y-%m-%d"))
        for uid, name in [("year", "年份"), ("quarter", "季度"), ("month", "月份"),
                          ("day", "日"), ("hour", "小时"), ("dayofweek", "星期序号")]:
            add("date_" + uid, "提取" + name, "dt." + uid,
                "周一为 0，周日为 6。" if uid == "dayofweek" else f"从日期中提取{name}并写入新列。",
                parse + "result = df.copy()\nresult[{{new}}] = dates.dt." + uid,
                date_col, _field("new", "新列名", _unique(name, self.cols)))
        add("date_diff", "相邻时间间隔", "diff", "计算与前几条记录的时间差，以天为单位。",
            parse + "result = df.copy()\nresult[{{new}}] = dates.diff({{n}}).dt.total_seconds() / 86400",
            date_col, _field("n", "相隔行数", 1), _field("new", "新列名", _unique("相差天数", self.cols)))
        add("date_offset", "日期偏移", "Timedelta", "按固定天数移动日期，负值表示向过去偏移。",
            parse + "result = df.copy()\nresult[{{date}}] = dates + pd.Timedelta(days={{n}})",
            date_col, _field("n", "天数", 7))
        if self.nums:
            add("resample", "按周期汇总", "resample", "按日、周、月、季度或年度汇总并绘制趋势。",
                parse + "series = df[{{col}}].set_axis(dates)\n"
                "totals = series[series.index.notna()].resample({{freq}}).agg({{agg}})\n"
                "result = totals.rename_axis('周期').reset_index(name='汇总值')",
                date_col, self.v, _select("freq", "周期", [("月", "MS"), ("周", "W"), ("日", "D"),
                                                         ("季度", "QS"), ("年", "YS")]),
                _select("agg", "聚合方式", [("求和", "sum"), ("平均", "mean"), ("最大", "max"),
                                           ("最小", "min"), ("计数", "count")]), chart="line")

    def strings(self):
        self.group = "文本处理"
        add = self.add
        parse = "s = df[{{col}}].astype('string')\n"
        transform = parse + "result = df.copy()\nresult[{{col}}] = s.str."
        for method, name, desc in [
            ("strip", "去除首尾空格", "去除两端空格、制表符和换行符。"),
            ("lower", "转换为小写", "将字母转成小写。"),
            ("upper", "转换为大写", "将字母转成大写。"),
            ("title", "单词首字母大写", "将英文文本转换为标题格式。"),
        ]:
            add("str_" + method, name, "str." + method, desc, transform + method + "()", self.x)
        token = str(self.first(self.by, "a"))[:1]
        add("str_len", "计算文本长度", "str.len", "统计每条文本中的字符数。",
            parse + "result = df.copy()\nresult[{{new}}] = s.str.len()",
            self.x, _field("new", "新列名", _unique("字符数", self.cols)))
        add("str_slice", "截取文本", "str.slice", "从 0 开始，包含起点，不包含终点。",
            transform + "slice({{start}}, {{stop}})", self.x, _field("start", "起点", 0), _field("stop", "终点", 2))
        add("str_contains", "包含关键词", "str.contains", "筛选出包含指定文本的记录。",
            parse + "result = df.loc[s.str.contains({{text}}, case={{case}}, regex=False, na=False)]",
            self.x, _field("text", "关键词", token), _flag("case", "大小写", "区分", "忽略", False))
        add("str_start", "前缀筛选", "str.startswith", "查找以指定字符开头的记录。",
            parse + "result = df.loc[s.str.startswith({{text}}, na=False)]", self.x, _field("text", "开头", token))
        add("str_replace", "替换部分文本", "str.replace", "将匹配到的片段替换为新文本，不使用正则。",
            transform + "replace({{old}}, {{new}}, regex=False)",
            self.x, _field("old", "查找", token), _field("new", "替换为", ""))
        add("str_extract", "正则提取", "str.extract", "提取首次匹配的内容，表达式需包含捕获组。",
            parse + "result = s.str.extract({{pattern}}, expand=True)",
            self.x, _field("pattern", "正则表达式", r"(\w+)"))
        add("str_split", "拆分为多列", "str.split", "按指定分隔符将文本拆成多个字段。",
            parse + "result = s.str.split({{sep}}, n={{n}}, regex=False, expand=True)",
            self.x, _field("sep", "分隔符", "-"), _field("n", "拆分次数", 2))
        if len(self.cols) >= 2:
            add("str_cat", "拼接两列文本", "str.cat", "把两列合成新的文本列，空值按空字符串处理。",
                parse + "other = df[{{other}}].astype('string')\nresult = df.copy()\n"
                "result[{{new}}] = s.str.cat(other, sep={{sep}}, na_rep='')",
                self.x, self.col("附加列", "other", self.other), _field("sep", "分隔符", " / "),
                _field("new", "新列名", _unique("拼接结果", self.cols)))

    def window(self):
        self.group = "窗口计算"
        add = self.add
        span = _field("n", "窗口大小", 7)
        lag = _field("n", "间隔行数", 1)
        for uid, name, expr, args in [
            ("rolling_mean", "移动平均", "rolling({{n}}, min_periods=1).mean()", [span]),
            ("rolling_sum", "滚动求和", "rolling({{n}}, min_periods=1).sum()", [span]),
            ("rolling_std", "滚动标准差", "rolling({{n}}, min_periods=2).std()", [span]),
            ("rolling_max", "滚动最大值", "rolling({{n}}, min_periods=1).max()", [span]),
            ("rolling_min", "滚动最小值", "rolling({{n}}, min_periods=1).min()", [span]),
            ("expanding", "扩展平均", "expanding().mean()", []),
            ("ewm", "指数移动平均", "ewm(span={{n}}, adjust=False).mean()", [span]),
            ("cumsum", "累计求和", "cumsum()", []),
            ("cummax", "累计最大值", "cummax()", []),
            ("cummin", "累计最小值", "cummin()", []),
            ("shift", "数据平移", "shift({{n}})", [lag]),
            ("diff", "相邻差分", "diff({{n}})", [lag]),
            ("pct_change", "变化率", "pct_change({{n}}, fill_method=None) * 100", [lag]),
        ]:
            label = name + (" (%)" if uid == "pct_change" else "")
            add(uid, name, expr.split("(")[0], f"按表中当前行顺序计算{name}，保留原索引。",
                "s = df[{{col}}].astype(float)\n"
                "result = s." + expr + "\nresult = result.to_frame(" + repr(label) + ")",
                self.v, *args, chart="line")
