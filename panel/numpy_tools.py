"""Data-aware NumPy recipes. Each template is standalone, editable Python."""
from __future__ import annotations

import numpy as np
import pandas as pd
from pandas.api import types

from catalog import _field, _select


def recipes(df, df2=None):
    menu = _Recipes(df)
    if menu.real:
        menu.statistics()
        menu.transforms()
        menu.selection()
        menu.pairs()
        if len(df):
            menu.signals()
    menu.arrays()
    menu.random()
    if menu.text:
        menu.strings()
    if menu.complex:
        menu.complex_parts()
    return menu.items


class _Recipes:
    def __init__(self, df):
        self.df = df
        self.items = []
        self.group = ""
        self.real, self.text, self.complex = [], [], []
        self.columns = list(df.columns)
        self.named = (df.columns.is_unique and len(self.columns) <= 256
                      and all(isinstance(c, str) and c for c in self.columns))
        for i, dtype in enumerate(df.dtypes):
            if types.is_complex_dtype(dtype):
                self.complex.append(i)
            elif types.is_numeric_dtype(dtype) and not types.is_bool_dtype(dtype):
                self.real.append(i)
            else:
                self.text.append(i)
        if self.real:
            primary = next((i for i in self.real if str(self.columns[i]) in
                            ("销售额", "收入", "金额")), self.real[0])
            self.real.remove(primary)
            self.real.insert(0, primary)
            self.col = self.selector(self.real)
            self.x = self.vector("x", "col")
            self.finite = self.x + "x = x[np.isfinite(x)]\n"
            # Do not round long integer IDs via float64 or overflow int64 sums.
            self.exact = ("s = " + self.source() + ".dropna()\n"
                          "x = s.to_numpy()\n"
                          "if np.issubdtype(x.dtype, np.integer):\n"
                          "    x = x.astype(object)\n"
                          "else:\n"
                          "    x = x.astype(float)\n"
                          "    x = x[np.isfinite(x)]\n")
        self.seed = _field("seed", "随机种子", 42)

    def selector(self, positions, key="col", label="数据列", offset=0):
        # Show familiar names for ordinary files. Positional selectors also work
        # with duplicate column names or a MultiIndex, without rewriting the df.
        if len(positions) > 256:
            return _field(key, label + "位置（从 0 起）", positions[offset])
        if self.named:
            choices = [(self.columns[i], self.columns[i]) for i in positions]
        else:
            choices = [(f"{i} · {self.columns[i]}", i) for i in positions]
        return _select(key, label, choices, choices[offset][1])

    def source(self, key="col"):
        template = "{{" + key + "}}"
        return ("df[" if self.named else "df.iloc[:, ") + template + "]"

    def vector(self, variable, key):
        return f"{variable} = {self.source(key)}.to_numpy(dtype=float, na_value=np.nan)\n"

    def add(self, uid, name, api, desc, code, *params, chart="table"):
        self.items.append(dict(id="np_" + uid, name=name, api="numpy." + api,
                               group=self.group, desc=desc, code=code,
                               params=list(params), chart=chart))

    def series(self, uid, name, api, desc, expression, *params, setup="", chart="line"):
        code = (self.x + setup + "values = " + expression + "\n"
                + f"result = pd.Series(values, index=df.index, name={name!r})")
        self.add(uid, name, api, desc, code, self.col, *params, chart=chart)

    def statistics(self):
        self.group = "描述统计"
        for fn, name in [
            ("mean", "平均值"), ("median", "中位数"), ("sum", "求和"),
            ("std", "标准差"), ("var", "方差"), ("max", "最大值"), ("min", "最小值"),
            ("ptp", "极差"), ("count_nonzero", "非零计数"),
        ]:
            spread = fn in ("std", "var")
            params = [_select("ddof", "计算方式", [("总体", 0), ("样本", 1)])] if spread else []
            expr = f"np.{fn}(x" + (", ddof={{ddof}}" if spread else "") + ")"
            if spread:
                expr += " if x.size > {{ddof}} else np.nan"
            elif fn not in ("sum", "count_nonzero"):
                expr += " if x.size else np.nan"
            setup = self.exact if fn in ("sum", "min", "max", "ptp") else self.finite
            self.add(fn, name, fn, f"对指定列的有限数值计算{name}，忽略缺失值和无穷大。",
                     setup + "value = " + expr + "\n"
                     + f"result = pd.DataFrame([{{'{name}': value, '有效行数': x.size}}])",
                     self.col, *params)
        self.add("percentile", "百分位数", "percentile", "按百分位查看数值分布，范围 0 至 100。",
                 self.finite + "q = np.atleast_1d({{q}})\n"
                 "values = np.percentile(x, q) if x.size else np.full(q.size, np.nan)\n"
                 "result = pd.DataFrame({'数值': values}, index=pd.Index(q, name='百分位'))",
                 self.col, dict(key="q", label="百分位", value="[5, 25, 50, 75, 95]"), chart="bar")
        self.add("quantile", "分位数", "quantile", "可选不同的分位数插值方法，范围 0 至 1。",
                 self.finite + "value = np.quantile(x, {{q}}, method={{method}}) if x.size else np.nan\n"
                 "result = pd.DataFrame([{'分位点': {{q}}, '数值': value}])",
                 self.col, _field("q", "分位点", .9),
                 _select("method", "插值", [("线性", "linear"), ("最近", "nearest"),
                                          ("向下", "lower"), ("向上", "higher")]))
        self.add("histogram", "直方图", "histogram", "自定义分箱数量，最后一区间包含右端点。",
                 self.finite + "counts, edges = np.histogram(x, bins={{bins}})\n"
                 "labels = [f'[{a:.5g}, {b:.5g}' + (']' if i == len(counts)-1 else ')')\n"
                 "          for i, (a, b) in enumerate(zip(edges, edges[1:]))]\n"
                 "result = pd.DataFrame({'区间': labels, '频数': counts})",
                 self.col, _field("bins", "分箱数", 12), chart="bar")
        self.add("unique", "唯一值频数", "unique", "统计指定数值列里每个有限值的出现次数。",
                 self.exact + "keys, counts = np.unique(x, return_counts=True)\n"
                 "result = pd.DataFrame({'频数': counts}, index=pd.Index(keys, name='数值'))",
                 self.col, chart="bar")
        for fn, label in [("argmin", "最小值所在行"), ("argmax", "最大值所在行")]:
            self.add(fn, label, fn, "忽略非有限值。相同极值只保留第一次出现的行。",
                     self.x + "rows = np.flatnonzero(np.isfinite(x))\n"
                     + f"result = df.iloc[[rows[np.{fn}(x[rows])]]] if rows.size else df.iloc[:0]", self.col)

    def transforms(self):
        self.group = "数值变换"
        for fn, label in [
            ("absolute", "绝对值"), ("negative", "取相反数"), ("sign", "符号"),
            ("square", "平方"), ("cbrt", "立方根"), ("floor", "向下取整"),
            ("ceil", "向上取整"), ("trunc", "截去小数"), ("deg2rad", "角度转弧度"),
            ("rad2deg", "弧度转角度"), ("sin", "正弦"), ("cos", "余弦"),
        ]:
            unit = "输入单位是弧度。" if fn in ("sin", "cos") else ""
            args = ", where=np.isfinite(x), out=np.full_like(x, np.nan)" if unit else ""
            self.series(fn, label, fn, f"逐项计算{label}，保留行索引。{unit}", f"np.{fn}(x{args})")
        for fn, label, domain in [
            ("sqrt", "平方根", "x >= 0"), ("log", "自然对数", "x > 0"),
            ("log10", "常用对数", "x > 0"), ("log1p", "加一取对数", "x > -1"),
            ("reciprocal", "取倒数", "x != 0"),
        ]:
            self.series(fn, label, fn, f"对满足 {domain} 的数计算{label}，其余位置留空。",
                        f"np.{fn}(x, where={domain}, out=np.full_like(x, np.nan))")
        self.series("round", "保留小数", "round", "保留指定小数位，负数可用于对十位、百位取整。",
                    "np.round(x, decimals={{n}})", _field("n", "小数位", 2))
        self.series("clip", "限制上下界", "clip", "把超出范围的值压到边界，默认使用第 5 和 95 百分位。",
                    "np.clip(x, {{low}}, {{high}})",
                    dict(key="low", label="下限", value="low"), dict(key="high", label="上限", value="high"),
                    setup="valid = x[np.isfinite(x)]\n"
                          "low, high = np.percentile(valid, [5, 95]) if valid.size else (0, 1)\n")
        self.series("nan_to_num", "填补非有限值", "nan_to_num", "分别替换缺失值、正无穷与负无穷。",
                    "np.nan_to_num(x, nan={{nan}}, posinf={{pos}}, neginf={{neg}})",
                    _field("nan", "缺失值", 0), _field("pos", "正无穷", 1), _field("neg", "负无穷", -1))
        self.series("normalize", "区间归一化", "true_divide", "把有限值缩放至 0 到 1，常数列取 0。",
                    "np.true_divide(x - lo, span or 1.0)", setup="x = np.where(np.isfinite(x), x, np.nan)\n"
                    "valid = x[np.isfinite(x)]\nlo = np.min(valid) if valid.size else 0\n"
                    "span = np.ptp(valid) if valid.size else 0\n")
        self.series("standardize", "标准化", "std", "减去均值并除以总体标准差，常数列取 0。",
                    "(x - center) / (scale or 1.0)", setup="x = np.where(np.isfinite(x), x, np.nan)\n"
                    "valid = x[np.isfinite(x)]\n"
                    "center, scale = (np.mean(valid), np.std(valid)) if valid.size else (0, 1)\n")
        self.series("nancumsum", "累计求和", "nancumsum", "沿当前行顺序累加，非有限值计为零。",
                    "np.nancumsum(np.where(np.isfinite(x), x, np.nan))")

    def selection(self):
        self.group = "条件与排序"
        self.series("where", "条件赋值", "where", "用阈值将有限数值映射到两个指定值，非有限位置留空。",
                    "np.where(np.isfinite(x), np.where(x >= {{threshold}}, {{yes}}, {{no}}), np.nan)",
                    _field("threshold", "阈值", 0), _field("yes", "大于等于", 1), _field("no", "小于", 0),
                    chart="table")
        self.series("select", "分位分组", "select", "按两个分位点分为低、中、高三档。相等值归入中档。",
                    "np.select([~np.isfinite(x), x < lo, x > hi], ['缺失', '低', '高'], default='中')",
                    _field("low", "低分位", .25), _field("high", "高分位", .75),
                    setup="valid = x[np.isfinite(x)]\n"
                          "lo, hi = np.quantile(valid, [{{low}}, {{high}}]) if valid.size else (0, 0)\n",
                    chart="table")
        self.add("isfinite", "保留有效行", "isfinite", "去掉指定列有缺失值或无穷大的整行。",
                 self.x + "result = df.loc[np.isfinite(x)]", self.col)
        self.add("isnan", "查找空值", "isnan", "只列出指定列缺失的行。",
                 self.x + "result = df.loc[np.isnan(x)]", self.col)
        self.add("isclose", "近似值筛选", "isclose", "匹配与指定值的绝对差不超过容差的行。",
                 self.x + "result = df.loc[np.isclose(x, {{target}}, atol={{atol}}, rtol=0)]",
                 self.col, _field("target", "目标值", 0), _field("atol", "容差", .01))
        self.add("argsort", "按列稳定排序", "argsort", "按选定列重排整张表，空值放在末尾。",
                 self.x + "order = np.argsort(x if {{asc}} else -x, stable=True)\n"
                 "result = df.iloc[order]", self.col,
                 _select("asc", "排序", [("升序", True), ("降序", False)]))
        self.add("sort", "数值排序", "sort", "只返回从小到大排列的数值列。",
                 self.x + "result = pd.Series(np.sort(x), name='排序值')", self.col, chart="line")
        self.add("top", "最大 N 行", "argpartition", "从有限数值中选出最大的 N 行，再按值降序。",
                 self.x + "rows = np.flatnonzero(np.isfinite(x))\n"
                 "n = max(0, min({{n}}, rows.size))\n"
                 "top = rows[np.argpartition(-x[rows], n-1)[:n]] if n else rows[:0]\n"
                 "result = df.iloc[top[np.argsort(-x[top])]]", self.col, _field("n", "行数", 10))

    def pairs(self):
        self.group = "线性代数"
        self.add("norm", "向量范数", "linalg.norm", "在有限数值上计算所选向量的长度。",
                 self.finite + "v = np.linalg.norm(x, ord={{ord}}) if x.size else np.nan\n"
                 "result = pd.DataFrame([{'范数': v}])",
                 self.col, _select("ord", "范数", [("L2", 2), ("L1", 1), ("非零个数", 0)]))
        if len(self.real) < 2:
            return
        self.group = "两列运算"
        a = self.selector(self.real, "a", "第一列")
        b = self.selector(self.real, "b", "第二列", 1)
        xy = self.vector("x", "a") + self.vector("y", "b")
        valid = xy + "keep = np.isfinite(x) & np.isfinite(y)\nx, y = x[keep], y[keep]\n"
        for fn, label in [
            ("add", "两列相加"), ("subtract", "两列相减"), ("multiply", "两列相乘"),
            ("divide", "两列相除"), ("maximum", "逐行较大值"), ("minimum", "逐行较小值"),
            ("hypot", "二维向量长度"),
        ]:
            safe = ", where=y != 0, out=np.full_like(x, np.nan)" if fn == "divide" else ""
            self.add(fn, label, fn, f"按行计算{label}。" + ("除数为零时留空。" if safe else ""),
                     xy + f"z = np.{fn}(x, y{safe})\nresult = pd.Series(z, index=df.index, name='{label}')",
                     a, b, chart="line")
        self.add("average", "加权平均", "average", "第二列为权重。忽略非有限数值，权重总和为零时留空。",
                 valid + "v = np.average(x, weights=y) if y.sum() != 0 else np.nan\n"
                 "result = pd.DataFrame([{'加权均值': v, '权重和': y.sum()}])",
                 a, self.selector(self.real, "b", "权重列", 1))
        self.add("corrcoef", "相关系数", "corrcoef", "使用成对有限值计算皮尔逊相关系数，常数列时留空。",
                 valid + "r = np.corrcoef(x, y)[0, 1] if x.size > 1 and np.ptp(x) and np.ptp(y) else np.nan\n"
                 "result = pd.DataFrame([{'相关系数': r, '有效样本数': x.size}])", a, b)
        self.add("cov", "协方差", "cov", "计算成对有限数值的样本协方差矩阵。",
                 valid + "m = np.cov(x, y) if x.size > 1 else np.full((2, 2), np.nan)\n"
                 "result = pd.DataFrame(m, index=['X', 'Y'], columns=['X', 'Y'])", a, b)
        self.add("column_stack", "拼成双列矩阵", "column_stack", "将两列按行对齐，显示它们的散点分布。",
                 xy + "result = pd.DataFrame(np.column_stack([x, y]), index=df.index, columns=['X', 'Y'])",
                 a, b, chart="scatter")
        for fn, label in [("intersect1d", "取交集"), ("union1d", "取并集"), ("setdiff1d", "取差集")]:
            self.add(fn, label, fn, f"分别排除两列的非有限值，再按从左到右的顺序{label}并去重。",
                     xy + f"result = pd.Series(np.{fn}(x[np.isfinite(x)], y[np.isfinite(y)]), name='值')",
                     a, b)
        self.group = "线性代数"
        self.add("dot", "向量点积", "dot", "使用成对有限数值计算两个向量的内积。",
                 valid + "result = pd.DataFrame([{'点积': np.dot(x, y)}])", a, b)
        matrix = valid + "A = np.column_stack([x, y])\n"
        self.add("rank", "矩阵秩", "linalg.matrix_rank", "计算两个列向量组成的矩阵的秩。",
                 matrix + "rank = np.linalg.matrix_rank(A) if A.size else 0\n"
                 "result = pd.DataFrame([{'秩': rank}])", a, b)
        self.add("svd", "奇异值分解", "linalg.svd", "只计算奇异值，无需生成大型方阵。",
                 matrix + "result = pd.Series(np.linalg.svd(A, compute_uv=False), name='奇异值')",
                 a, b, chart="bar")
        self.add("lstsq", "最小二乘拟合", "linalg.lstsq", "用第一列拟合第二列，含截距，按 X 升序查看拟合值。",
                 valid + "A = np.column_stack([x, np.ones_like(x)])\n"
                 "coef = np.linalg.lstsq(A, y, rcond=None)[0] if x.size else np.full(2, np.nan)\n"
                 "result = pd.DataFrame({'拟合值': A @ coef, '实际值': y}, index=pd.Index(x, name='X')).sort_index()",
                 a, b, chart="line")

    def signals(self):
        self.group = "序列与频谱"
        for fn, label in [("maximum", "累计最大值"), ("minimum", "累计最小值")]:
            self.series("cum_" + fn, label, fn, "按行顺序累计比较，遇到缺失值后向下传播。",
                        f"np.{fn}.accumulate(x)")
        self.add("diff", "相邻差分", "diff", "返回相邻行之间的一阶或高阶差分。",
                 self.x + "n = {{n}}\nresult = pd.Series(np.diff(x, n=n), index=df.index[n:], name='差分')",
                 self.col, _field("n", "阶数", 1), chart="line")
        self.series("roll", "循环移动", "roll", "正数向下移动，移出末尾的值回到开头。",
                    "np.roll(x, {{shift}})", _field("shift", "偏移量", 1))
        if len(self.df) >= 2:
            self.series("gradient", "离散梯度", "gradient", "按等间隔样本计算一阶导数，端点采用单侧差分。",
                        "np.gradient(x, {{dx}})", _field("dx", "采样间隔", 1.0))
        self.add("convolve", "卷积移动平均", "convolve", "计算完整窗口的等权平均，结果与窗口末行对齐。",
                 self.x + "n = max(1, min({{n}}, x.size))\n"
                 "avg = np.convolve(x, np.ones(n) / n, mode='valid')\n"
                 "result = pd.Series(avg, index=df.index[n-1:], name='移动平均')",
                 self.col, _field("n", "窗口", min(7, len(self.df))), chart="line")
        signal = self.x + "x = np.where(np.isfinite(x), x, 0.0)\n"
        self.add("fft", "傅里叶变换", "fft.fft", "假设等间隔采样，非有限值按零处理。显示归一化双边幅度谱。",
                 signal + "f = np.fft.fftfreq(x.size, d={{dx}})\n"
                 "amplitude = np.abs(np.fft.fft(x)) / x.size\n"
                 "result = pd.Series(amplitude, index=pd.Index(f, name='频率'), name='幅度').sort_index()",
                 self.col, _field("dx", "采样间隔", 1.0), chart="line")
        self.add("rfft", "单边幅度谱", "fft.rfft", "等间隔实数信号的单边频谱，非有限值按零处理。",
                 signal + "f = np.fft.rfftfreq(x.size, d={{dx}})\n"
                 "amplitude = np.abs(np.fft.rfft(x)) / x.size\n"
                 "amplitude[1:(x.size + 1)//2] *= 2\n"
                 "result = pd.Series(amplitude, index=pd.Index(f, name='频率'), name='幅度')",
                 self.col, _field("dx", "采样间隔", 1.0), chart="line")
        self.add("lowpass", "低通滤波", "fft.irfft", "保留不高于指定截止频率的成分，非有限值按零处理。",
                 signal + "spectrum = np.fft.rfft(x)\n"
                 "spectrum[np.fft.rfftfreq(x.size, d={{dx}}) > {{cutoff}}] = 0\n"
                 "smooth = np.fft.irfft(spectrum, n=x.size)\n"
                 "result = pd.Series(smooth, index=df.index, name='滤波值')",
                 self.col, _field("dx", "采样间隔", 1.0), _field("cutoff", "截止频率", .1), chart="line")

    def arrays(self):
        self.group = "数组操作"
        self.add("shape", "数组形状", "shape", "查看主表的行数、列数和元素总数。",
                 "rows, cols = np.shape(df)\n"
                 "result = pd.DataFrame([{'行数': rows, '列数': cols, '元素数': rows * cols}])")
        self.add("arange", "生成等差数列", "arange", "可调整起点、终点和步长，不包含终点。",
                 "result = pd.Series(np.arange({{start}}, {{stop}}, {{step}}), name='数值')",
                 _field("start", "起点", 0), _field("stop", "终点", 20), _field("step", "步长", 1), chart="line")
        self.add("linspace", "等距采样", "linspace", "按指定点数在闭区间内等距取值。",
                 "result = pd.Series(np.linspace({{start}}, {{end}}, {{n}}), name='采样点')",
                 _field("start", "起点", 0), _field("end", "终点", 1), _field("n", "点数", 11), chart="line")
        self.add("flip", "反转行序", "flip", "按行反向排列数据，保留原始索引。",
                 "result = df.iloc[np.flip(np.arange(len(df)))]")
        if self.real:
            self.add("reshape", "重排为矩阵", "reshape", "按指定列宽逐行排列，末行不足的部分补空值。",
                     self.x + "width = {{width}}\n"
                     "padded = np.pad(x, (0, -x.size % width), constant_values=np.nan)\n"
                     "result = pd.DataFrame(np.reshape(padded, (-1, width)))",
                     self.col, _field("width", "每行列数", 4))
            self.add("split", "均分批次", "array_split", "将一列按原顺序分成多份，长度可相差一行。",
                     self.x + "parts = np.array_split(x, {{n}})\n"
                     "result = pd.DataFrame({f'批次 {i+1}': pd.Series(v) for i, v in enumerate(parts)})",
                     self.col, _field("n", "批次数", 3))
            self.add("asarray", "转换数组类型", "asarray", "将选中列转换为指定浮点精度的 NumPy 数组。",
                     self.x + "result = pd.Series(np.asarray(x, dtype={{dtype}}), index=df.index, name='数值')",
                     self.col, _select("dtype", "类型", [("float64", "float64"), ("float32", "float32")]))
            self.add("repeat", "重复元素", "repeat", "按顺序逐个重复前 N 个数值。",
                     self.x + "result = pd.Series(np.repeat(x[:{{n}}], {{times}}), name='重复值')",
                     self.col, _field("n", "前 N 行", 10), _field("times", "重复次数", 2))

    def random(self):
        self.group = "随机抽样"
        rng = "rng = np.random.default_rng({{seed}})\n"
        self.add("permutation", "随机打乱", "random.Generator.permutation", "打乱整张表的行序，保留原始索引。",
                 rng + "result = df.iloc[rng.permutation(len(df))]", self.seed)
        if len(self.df):
            self.add("choice", "随机抽样", "random.Generator.choice", "固定随机种子，可切换有放回与无放回抽样。",
                     rng + "replace = {{replace}}\nn = {{n}} if replace else min({{n}}, len(df))\n"
                     "result = df.iloc[rng.choice(len(df), n, replace=replace)]", self.seed,
                     _field("n", "样本数", min(10, len(self.df))),
                     _select("replace", "抽样", [("无放回", False), ("有放回", True)]))
        for fn, name, expr, fields in [
            ("normal", "正态分布", "{{mu}}, {{sigma}}", [_field("mu", "均值", 0), _field("sigma", "标准差", 1)]),
            ("uniform", "均匀分布", "{{low}}, {{high}}", [_field("low", "下界", 0), _field("high", "上界", 1)]),
            ("poisson", "泊松分布", "{{lam}}", [_field("lam", "均值", 5)]),
        ]:
            self.add(fn, name, "random.Generator." + fn, f"从{name}生成可复现的随机样本。",
                     rng + "values = rng." + fn + "(" + expr + ", size={{n}})\n"
                     "result = pd.Series(values, name='样本')", *fields, _field("n", "样本数", 1000),
                     self.seed, chart="hist")

    def strings(self):
        self.group = "文本运算"
        col = self.selector(self.text, label="文本列")
        setup = ("s = " + self.source() + ".astype('string')\n"
                 "x = np.asarray(s.fillna(''), dtype=np.dtypes.StringDType())\n")
        for fn, name in [("str_len", "文本长度"), ("upper", "转换大写"), ("lower", "转换小写"),
                         ("strip", "去除两端空格"), ("isnumeric", "判断数值字符")]:
            self.add("str_" + fn, name, "strings." + fn, f"将选定列视为文本，{name}，保留缺失值。",
                     setup + f"values = np.strings.{fn}(x)\n"
                     + f"result = pd.Series(values, index=df.index, name='{name}').mask(s.isna())", col)

    def complex_parts(self):
        self.group = "复数运算"
        col = self.selector(self.complex, label="复数列")
        for fn, name in [("real", "实部"), ("imag", "虚部"), ("angle", "相位角"), ("absolute", "模长")]:
            self.add("complex_" + fn, name, fn, f"逐个计算复数的{name}。",
                     "x = " + self.source() + ".to_numpy(dtype=complex)\n"
                     + f"result = pd.Series(np.{fn}(x), index=df.index, name='{name}')",
                     col, chart="line")
