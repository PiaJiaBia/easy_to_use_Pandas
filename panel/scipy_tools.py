"""SciPy operations for the current table. Generated code only needs pd, np and df."""

import numpy as np
from pandas.api import types

from catalog import _field, _select


def recipes(df, df2=None):
    """Only offer data-dependent operations when the default sample supports them."""
    menu = _Menu(df)
    if menu.nums:
        menu.statistics()
    if menu.cols and len(df):
        menu.counts()
    if menu.nums:
        menu.tests()
    menu.distributions()
    if menu.nums and menu.n >= 2:
        menu.signals()
        menu.interpolation()
        menu.optimization()
        menu.integrals()
    if menu.paired:
        menu.distances()
    if menu.nums:
        menu.linear_algebra()
    return menu.items


# Keep row positions when transforming a column. For statistical summaries use
# finite observations. Paired measurements must drop invalid rows together.
_SERIES = (
    "s = df[{{col}}].astype(float)\n"
    "s = s.where(np.isfinite(s))\n"
)
_SAMPLE = _SERIES + "x = s.dropna().to_numpy()\n"
_PAIR = (
    "a = df[[{{x}}, {{y}}]].to_numpy(dtype=float, na_value=np.nan)\n"
    "a = a[np.isfinite(a).all(axis=1)]\n"
    "x, y = a.T\n"
)
_REGULAR = (
    "# 假定相邻行等间隔，内部缺失值线性补齐，两端取最近观测。\n"
    + _SERIES + "x = s.interpolate(limit_direction='both').to_numpy()\n"
)
_TEST = "result = pd.DataFrame([{'统计量': test.statistic, 'p 值': test.pvalue}])"


class _Menu:
    def __init__(self, df):
        self.items = []
        self.paired = False
        self.prefix = ""
        if not df.columns.is_unique or any(type(c) not in (str, int) for c in df.columns):
            df = df.copy(deep=False)
            df.columns = [f"{i + 1} · {c}" for i, c in enumerate(df.columns)]
            self.prefix = (
                "df = df.copy(deep=False)\n"
                "df.columns = [f'{i + 1} · {c}' for i, c in enumerate(df.columns)]\n"
            )
        self.cols = list(df.columns)
        self.nums = []
        counts, varying = {}, {}
        for c, dtype in df.dtypes.items():
            if (not types.is_numeric_dtype(dtype) or types.is_bool_dtype(dtype)
                    or types.is_complex_dtype(dtype)):
                continue
            x = df[c].to_numpy(dtype=float, na_value=np.nan)
            valid = x[np.isfinite(x)]
            if len(valid):
                self.nums.append(c)
                counts[c] = len(valid)
                varying[c] = valid.min() != valid.max()
        if not self.nums:
            return
        default = max(self.nums, key=lambda c: (varying[c], counts[c], c in ("销售额", "金额")))
        self.n = counts[default]
        self.varying = varying[default]
        fields = [(c, c) for c in self.nums]
        self.col = _select("col", "数值列", fields, default)
        a = df[default].to_numpy(dtype=float, na_value=np.nan)
        self.window = min(11, len(df) if len(df) % 2 else len(df) - 1)
        for other in self.nums:
            if other == default:
                continue
            b = df[other].to_numpy(dtype=float, na_value=np.nan)
            valid = np.isfinite(a) & np.isfinite(b)
            if not valid.any():
                continue
            x, y = a[valid], b[valid]
            self.paired = True
            self.xy = (_select("x", "X 列", fields, default), _select("y", "Y 列", fields, other))
            self.n_pair = len(x)
            self.pair_varies = np.ptp(x) > 0 and np.ptp(y) > 0
            self.diff_varies = np.ptp(x - y) > 0
            self.nonzero = x.any() and y.any()
            if self.pair_varies and self.n_pair >= 3:
                break

    def add(self, key, name, path, desc, body, *params, chart="table"):
        module, function = path.rsplit(".", 1)
        statement = "from scipy import " + module.split(".")[0]
        code = statement + "\n" + self.prefix + body.replace("$fn", f"{module}.{function}")
        self.items.append(dict(id="sp_" + key, group=self.group, name=name, api="scipy." + path,
                               desc=desc, code=code, params=list(params), chart=chart))

    def counts(self):
        self.group = "统计分析"
        source = next((c for c in self.cols if c not in self.nums), self.cols[0])
        self.add("frequency", "类别频数排名", "stats.rankdata", "按各取值的出现次数排名，相同频数并列。",
                 "counts = df[{{col}}].astype('string').value_counts()\n"
                 "result = pd.DataFrame({'取值': counts.index, '次数': counts.values,\n"
                 "                       '排名': $fn(-counts.values, method='dense')})",
                 _select("col", "数据列", [(c, c) for c in self.cols], source), chart="bar")

    def statistics(self):
        self.group = "统计分析"
        if self.varying:
            self.add("zscore", "Z 分数标准化", "stats.zscore", "按标准差度量与均值的偏离，保留原始行索引。",
                     _SERIES + "z = $fn(s.to_numpy(), ddof={{ddof}}, nan_policy='omit')\n"
                     "result = pd.DataFrame({'Z 分数': z, '原值': s}, index=df.index)",
                     self.col, _select("ddof", "标准差", [("总体", 0), ("样本", 1)]), chart="line")
        self.add("rankdata", "数值排名", "stats.rankdata", "从小到大排名，可调整并列值处理方式。",
                 _SERIES + "r = $fn(s.to_numpy(), method={{method}}, nan_policy='omit')\n"
                 "result = pd.DataFrame({'排名': r, '原值': s}, index=df.index)", self.col,
                 _select("method", "并列处理", [("平均", "average"), ("最小", "min"), ("最大", "max"),
                                                 ("连续", "dense"), ("按行", "ordinal")]))
        self.add("trim_mean", "截尾均值", "stats.trim_mean", "按比例去掉两端极值后计算平均值。",
                 _SAMPLE + "result = pd.DataFrame([{'截尾均值': $fn(x, {{p}}), '原均值': x.mean()}])",
                 self.col, _field("p", "每端比例", .1))
        self.add("iqr", "四分位距", "stats.iqr", "计算两个百分位点之间的差值，默认是四分位距。",
                 _SAMPLE + "result = pd.DataFrame({'分位距': [$fn(x, rng=({{lo}}, {{hi}}))]})",
                 self.col, _field("lo", "下百分位", 25), _field("hi", "上百分位", 75))
        self.add("mad", "中位绝对偏差", "stats.median_abs_deviation", "观察绝对偏差的中位数。",
                 _SAMPLE + "result = pd.DataFrame([{'中位数': np.median(x), 'MAD': $fn(x)}])", self.col)
        if self.n >= 2:
            self.add("sem", "均值标准误", "stats.sem", "估计样本均值的标准误。",
                     _SAMPLE + "result = pd.DataFrame([{'均值': x.mean(), '标准误': $fn(x)}])", self.col)
        if self.varying:
            self.add("describe", "描述性统计", "stats.describe", "汇总有效观测数、范围、样本方差和高阶矩。",
                     _SAMPLE + "d = $fn(x)\n"
                     "result = pd.DataFrame([{'样本量': d.nobs, '最小值': d.minmax[0], '最大值': d.minmax[1],\n"
                     "    '均值': d.mean, '方差': d.variance, '偏度': d.skewness, '超额峰度': d.kurtosis}])",
                     self.col)
            for key, title in [("skew", "偏度"), ("kurtosis", "超额峰度")]:
                self.add(key, title, "stats." + key, "按有限观测计算" + title + "。",
                         _SAMPLE + "result = pd.DataFrame({'" + title + "': [$fn(x, bias={{bias}})]})",
                         self.col, _select("bias", "偏差校正", [("关闭", True), ("开启", False)]))
        if not self.paired or not self.pair_varies:
            return
        for key, title in [("pearsonr", "皮尔逊相关"), ("spearmanr", "斯皮尔曼相关"), ("kendalltau", "肯德尔相关")]:
            if self.n_pair < 3 and key == "spearmanr":
                continue
            self.add(key, title, "stats." + key, "仅保留两列均有效的配对，计算相关系数与双侧 p 值。",
                     _PAIR + "r = $fn(x, y)\n"
                     "result = pd.DataFrame([{'配对数': len(x), '相关系数': r.statistic, 'p 值': r.pvalue}])",
                     *self.xy)

    def tests(self):
        self.group = "假设检验"
        side = _select("alt", "备择假设", [("双侧", "two-sided"), ("小于", "less"), ("大于", "greater")])
        if self.varying:
            self.add("ttest_1samp", "单样本 t 检验", "stats.ttest_1samp", "检验样本均值是否与给定总体均值有差异。",
                     _SAMPLE + "test = $fn(x, popmean={{mu}}, alternative={{alt}})\n" + _TEST,
                     self.col, _field("mu", "假设均值", 0), side)
            if self.n >= 3:
                self.add("shapiro", "正态性检验", "stats.shapiro", "Shapiro–Wilk 检验，超出 5,000 条时固定种子抽样。",
                         _SAMPLE + "if len(x) > 5000:\n"
                         "    x = np.random.default_rng(42).choice(x, 5000, replace=False)\n"
                         "test = $fn(x)\n" + _TEST, self.col)
            if self.n >= 8:
                self.add("normaltest", "偏度峰度联合检验", "stats.normaltest",
                         "D’Agostino–Pearson 正态性检验，至少需要 8 个样本。",
                         _SAMPLE + "test = $fn(x)\n" + _TEST, self.col)
        if self.paired and self.diff_varies:
            self.add("ttest_rel", "配对 t 检验", "stats.ttest_rel", "检验配对观测的平均差值是否为零。",
                     _PAIR + "test = $fn(x, y, alternative={{alt}})\n" + _TEST, *self.xy, side)
        if self.paired and self.n_pair >= 2 and self.pair_varies:
            independent = (
                "x = df[{{x}}].astype(float).to_numpy()\n"
                "y = df[{{y}}].astype(float).to_numpy()\n"
                "x, y = x[np.isfinite(x)], y[np.isfinite(y)]\n"
            )
            for key, name, code, desc in [
                ("ttest_ind", "独立样本 t 检验", "$fn(x, y, equal_var=False)", "Welch 检验比较均值，不假设方差相等。"),
                ("mannwhitneyu", "Mann–Whitney 检验", "$fn(x, y)", "用秩比较两组的分布。"),
                ("ks_2samp", "双样本 KS 检验", "$fn(x, y)", "比较两个连续分布的经验分布函数。"),
                ("levene", "方差齐性检验", "$fn(x, y)", "比较两组方差是否相等。"),
            ]:
                if key == "levene" and self.n_pair < 3:
                    continue
                self.add(key, name, "stats." + key, "请选取独立且可比的两列样本。" + desc,
                         independent + "test = " + code + "\n" + _TEST, *self.xy)

    def distributions(self):
        self.group = "概率分布"
        if self.nums:
            self.add("ecdf", "经验分布函数", "stats.ecdf", "各观测值对应的累计样本比例。",
                     _SAMPLE + "cdf = $fn(x).cdf\n"
                     "result = pd.DataFrame({'累计概率': cdf.probabilities}, index=cdf.quantiles)\n"
                     "result.index.name = '观测值'", self.col, chart="line")
            if self.varying:
                self.add("kde", "核密度估计", "stats.gaussian_kde", "用高斯核平滑样本分布，最多抽取一万行。",
                         _SAMPLE + "if len(x) > 10000:\n"
                         "    x = np.random.default_rng(42).choice(x, 10000, replace=False)\n"
                         "density = $fn(x, bw_method={{bw}})\n"
                         "grid = np.linspace(x.min(), x.max(), 160)\n"
                         "result = pd.DataFrame({'概率密度': density(grid)}, index=grid).rename_axis('观测值')",
                         self.col, _select("bw", "带宽规则", [("Scott", "scott"), ("Silverman", "silverman")]),
                         chart="line")
                self.add("probplot", "正态概率图", "stats.probplot", "比较样本分位数与正态分布的理论分位数。",
                         _SAMPLE + "theory, sample = $fn(x, dist='norm', fit=False)\n"
                         "result = pd.DataFrame({'理论分位数': theory, '样本分位数': sample})",
                         self.col, chart="scatter")
        for key, name, column in [("pdf", "正态概率密度", "概率密度"), ("cdf", "正态累积概率", "累积概率")]:
            self.add("norm_" + key, name, "stats.norm." + key, "按指定均值与标准差绘制理论正态分布。",
                     "mu, sd = {{mean}}, {{sd}}\n"
                     "if sd <= 0:\n    raise ValueError('标准差必须为正数')\n"
                     "grid = np.linspace(mu - 4 * sd, mu + 4 * sd, 201)\n"
                     "values = $fn(grid, loc=mu, scale=sd)\n"
                     "result = pd.DataFrame({'" + column + "': values}, index=grid).rename_axis('x')",
                     _field("mean", "均值", 0), _field("sd", "标准差", 1), chart="line")
        self.add("norm_ppf", "正态分位数", "stats.norm.ppf", "给出指定累计概率对应的标准正态分位数。",
                 "p = {{p}}\nresult = pd.DataFrame({'累计概率': [p], '分位数': [$fn(p)]})",
                 _field("p", "累计概率", .975))
        self.add("binom_pmf", "二项分布", "stats.binom.pmf", "计算独立试验中恰好成功各次数的概率。",
                 "n, p = {{n}}, {{p}}\n"
                 "if not 0 <= n <= 10000 or not 0 <= p <= 1:\n    raise ValueError('次数须为 0 至 10000，概率须为 0 至 1')\n"
                 "k = np.arange(n + 1)\n"
                 "result = pd.DataFrame({'概率': $fn(k, n, p)}, index=k).rename_axis('成功次数')",
                 _field("n", "试验次数", 12), _field("p", "成功概率", .5), chart="bar")
        self.add("poisson_pmf", "泊松分布", "stats.poisson.pmf", "计算固定区间内各事件次数的概率。",
                 "mu = {{rate}}\n"
                 "if not 0 < mu <= 10000:\n    raise ValueError('平均次数须大于 0 且不超过 10000')\n"
                 "k = np.arange(int(stats.poisson.ppf(.9999, mu)) + 1)\n"
                 "result = pd.DataFrame({'概率': $fn(k, mu)}, index=k).rename_axis('事件次数')",
                 _field("rate", "平均次数", 5), chart="bar")

    def signals(self):
        self.group = "信号处理"
        win = _field("window", "窗口", self.window)
        for name, path, op, title, params in [
            ("高斯平滑", "ndimage.gaussian_filter1d", "$fn(x, sigma={{sigma}})", "平滑值",
             [_field("sigma", "标准差", 2)]),
            ("均值滤波", "ndimage.uniform_filter1d", "$fn(x, size={{window}})", "局部均值", [win]),
            ("中值滤波", "ndimage.median_filter", "$fn(x, size={{window}})", "局部中位数", [win]),
            ("去趋势", "signal.detrend", "$fn(x, type={{mode}})", "残差",
             [_select("mode", "去除趋势", [("线性", "linear"), ("常数", "constant")])]),
            ("包络提取", "signal.hilbert", "np.abs($fn(x))", "包络", []),
            ("多项式平滑", "signal.savgol_filter", "$fn(x, {{window}}, {{degree}})", "平滑值",
             [win, _field("degree", "阶数", 2)]),
        ]:
            if "savgol" in path and self.window < 3:
                continue
            self.add(path.split(".")[-1], name, path, "对等间隔序列按行处理，缺失值先线性补齐。",
                     _REGULAR + "values = " + op + "\n"
                     "result = pd.DataFrame({'" + title + "': values, '原值': s}, index=df.index)",
                     self.col, *params, chart="line")
        if self.n >= 3:
            self.add("find_peaks", "寻找波峰", "signal.find_peaks", "找出局部极大值，位置从第 0 行计数。",
                     _REGULAR + "peaks, _ = $fn(x, distance={{gap}}, prominence={{p}})\n"
                     "result = pd.DataFrame({'行位置': peaks, '峰值': x[peaks]})", self.col,
                     _field("gap", "最小间距", 2), _field("p", "最小突出度", 0), chart="scatter")
        rate = _field("rate", "采样率", 1)
        for key, name, args, params in [
            ("periodogram", "周期图", "", []),
            ("welch", "Welch 功率谱", ", nperseg={{length}}", [_field("length", "分段长度", min(256, self.n))])
        ]:
            self.add(key, name, "signal." + key, "估计均匀采样信号的功率谱密度，采样率单位为 Hz。",
                     _REGULAR + "freq, power = $fn(x, fs={{rate}}" + args + ")\n"
                     "result = pd.DataFrame({'功率谱密度': power}, index=freq).rename_axis('频率 (Hz)')",
                     self.col, rate, *params, chart="line")
        self.add("rfft", "实数傅里叶变换", "fft.rfft", "计算去均值后的单边频谱，显示频域系数的模。",
                 _REGULAR + "freq = fft.rfftfreq(len(x), d=1 / {{rate}})\n"
                 "magnitude = np.abs($fn(x - x.mean()))\n"
                 "result = pd.DataFrame({'系数模': magnitude}, index=freq).rename_axis('频率 (Hz)')",
                 self.col, rate, chart="line")

    def interpolation(self):
        self.group = "插值与拟合"
        for key, name, extra in [
            ("PchipInterpolator", "保形插值", ""),
            ("CubicSpline", "三次样条插值", ""),
            ("make_interp_spline", "线性插值", ", k=1"),
        ]:
            self.add(key, name, "interpolate." + key, "按行号插值，仅在有效观测范围内重采样。",
                     _SERIES + "pos = np.flatnonzero(s.notna())\n"
                     "fn = $fn(pos, s.dropna().to_numpy()" + extra + ")\n"
                     "grid = np.linspace(pos.min(), pos.max(), {{n}})\n"
                     "result = pd.DataFrame({'插值': fn(grid)}, index=grid).rename_axis('原行位置')",
                     self.col, _field("n", "采样点数", 150), chart="line")
        if self.paired and self.pair_varies:
            self.add("linregress", "线性回归", "stats.linregress", "按 y = 斜率 × x + 截距 拟合完整观测对。",
                     _PAIR + "fit = $fn(x, y)\n"
                     "result = pd.DataFrame([{'斜率': fit.slope, '截距': fit.intercept,\n"
                     "                        'R²': fit.rvalue**2, 'p 值': fit.pvalue}])", *self.xy)
            if self.n_pair > 2:
                self.add("curve_fit", "直线拟合值", "optimize.curve_fit", "拟合一条直线，返回每条观测的拟合值与残差。",
                         _PAIR + "def model(x, k, b):\n    return k * x + b\n"
                         "params, _ = $fn(model, x, y)\n"
                         "pred = model(x, *params)\n"
                         "result = pd.DataFrame({'X': x, '实际值': y, '拟合值': pred, '残差': y - pred})",
                         *self.xy, chart="scatter")

    def optimization(self):
        self.group = "优化求解"
        if self.varying:
            self.add("minimize_scalar", "最小损失位置", "optimize.minimize_scalar",
                     "寻找使绝对误差或平方误差总和最小的常数。",
                     _SAMPLE + "def loss(c):\n    return np.sum(np.abs(x - c)**{{power}})\n"
                     "solution = $fn(loss, bounds=(x.min(), x.max()), method='bounded')\n"
                     "result = pd.DataFrame([{'最优常数': solution.x, '总损失': solution.fun,\n"
                     "                        '已收敛': solution.success}])",
                     self.col, _select("power", "损失", [("平方误差", 2), ("绝对误差", 1)]))
        self.add("least_squares", "稳健趋势拟合", "optimize.least_squares",
                 "按原行位置拟合直线，选择损失函数调节异常值对趋势的影响。",
                 _SERIES + "t = np.flatnonzero(s.notna())\ny = s.dropna().to_numpy()\n"
                 "model = $fn(lambda p: p[0]*t + p[1] - y, [0., np.median(y)], loss={{loss}})\n"
                 "k, b = model.x\n"
                 "result = pd.DataFrame({'拟合值': k*np.arange(len(s)) + b, '原值': s}, index=df.index)",
                 self.col, _select("loss", "损失函数", [("平滑绝对值", "soft_l1"), ("Huber", "huber"),
                                                       ("平方误差", "linear")]), chart="line")
        if self.paired and self.n_pair >= 2:
            self.add("nnls", "非负最小二乘", "optimize.nnls", "限制斜率与截距均为非负数，拟合两列完整观测。",
                     _PAIR + "coef, residual = $fn(np.column_stack([x, np.ones(len(x))]), y)\n"
                     "result = pd.DataFrame([{'斜率': coef[0], '截距': coef[1], '残差范数': residual}])",
                     *self.xy)

    def integrals(self):
        self.group = "数值积分"
        step = _field("dx", "采样间隔", 1)
        for fn, name in [("trapezoid", "梯形法"), ("simpson", "辛普森法")]:
            if fn == "simpson" and self.n < 3:
                continue
            self.add(fn, name + "积分", "integrate." + fn, "按等间隔采样计算有符号积分，缺失值先线性补齐。",
                     _REGULAR + "result = pd.DataFrame({'积分': [$fn(x, dx={{dx}})]})", self.col, step)
            self.add("cumulative_" + fn, name + "累计积分", "integrate.cumulative_" + fn,
                     "从 0 开始逐点累计积分，保留行索引。",
                     _REGULAR + "area = $fn(x, dx={{dx}}, initial=0.)\n"
                     "result = pd.DataFrame({'累计积分': area}, index=df.index)",
                     self.col, step, chart="line")

    def distances(self):
        self.group = "距离计算"
        for key, title in [("euclidean", "欧氏距离"), ("cityblock", "曼哈顿距离"),
                           ("chebyshev", "切比雪夫距离"), ("cosine", "余弦距离"),
                           ("correlation", "相关距离"), ("minkowski", "闵可夫斯基距离")]:
            if (key == "cosine" and not self.nonzero) or (key == "correlation" and not self.pair_varies):
                continue
            minkowski = key == "minkowski"
            self.add(key, title, "spatial.distance." + key, "将两列视为等长向量，仅使用两列均非空的坐标。",
                     _PAIR + "d = $fn(x, y" + (", p={{p}}" if minkowski else "") + ")\n"
                     "result = pd.DataFrame([{'有效维数': len(x), '" + title + "': d}])",
                     *self.xy, *([_field("p", "阶数", 3)] if minkowski else []))
        self.add("cdist", "点间距离矩阵", "spatial.distance.cdist", "将每行视为二维点，计算前 N 个有效点之间的距离。",
                 _PAIR + "n = {{n}}\nif not 1 <= n <= 200:\n    raise ValueError('请选择 1 至 200 个点')\n"
                 "dist = $fn(a[:n], a[:n], metric={{metric}})\n"
                 "result = pd.DataFrame(dist).rename_axis('点序号')",
                 *self.xy, _field("n", "点数", 10),
                 _select("metric", "距离", [("欧氏", "euclidean"), ("曼哈顿", "cityblock")]))

    def linear_algebra(self):
        self.group = "线性代数"
        self.add("norm", "向量范数", "linalg.norm", "计算单个数值列的向量范数。",
                 _SAMPLE + "result = pd.DataFrame({'范数': [$fn(x, ord={{ord}})]})",
                 self.col, _select("ord", "阶数", [("1 范数", 1), ("2 范数", 2)], 2))
        if not self.paired:
            return
        self.add("svdvals", "矩阵奇异值", "linalg.svdvals", "计算两列构成矩阵的奇异值。",
                 _PAIR + "result = pd.DataFrame({'奇异值': $fn(a)})", *self.xy, chart="bar")
        self.add("pinv", "广义逆矩阵", "linalg.pinv", "对两列有效观测构成的矩阵求广义逆，转置后便于逐行检查。",
                 _PAIR + "result = pd.DataFrame($fn(a).T, columns=['分量 1', '分量 2'])", *self.xy)
        if self.n_pair >= 2:
            self.add("eigh", "协方差特征分解", "linalg.eigh", "对两列的样本协方差矩阵进行特征分解。",
                     _PAIR + "values, vec = $fn(np.cov(a, rowvar=False))\n"
                     "result = pd.DataFrame({'特征值': values, 'X 系数': vec[0], 'Y 系数': vec[1]})", *self.xy)
            self.add("lstsq", "最小二乘解", "linalg.lstsq", "求线性方程组的最小二乘解，附设计矩阵的秩。",
                     _PAIR + "coef, _, rank, _ = $fn(np.column_stack([x, np.ones(len(x))]), y)\n"
                     "result = pd.DataFrame([{'斜率': coef[0], '截距': coef[1], '矩阵秩': rank}])", *self.xy)
