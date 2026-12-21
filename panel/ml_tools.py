"""Editable scikit-learn workflows bound to the current table.

Template values contain Python literals. Model recipes fit preprocessing inside
the model pipeline, including in cross-validation. Standalone transforms operate
on the whole current table for exploration.
"""
from textwrap import dedent

import numpy as np
import pandas as pd
from pandas.api import types


def _param(key, label, value, choices=None):
    p = dict(key=key, label=label, value=repr(value))
    if choices:
        p["options"] = [dict(label=str(x), value=repr(x)) for x in choices]
    return p


def _features(columns, selected=None):
    selected = columns[:8] if selected is None else selected
    return dict(_param("features", "特征列", selected, columns), multiple=True,
                selected=[repr(c) for c in selected])


def _schema(frame, var):
    if frame.columns.is_unique and all(type(c) is str and c.strip() for c in frame.columns):
        return frame, ""
    frame = frame.copy(deep=False)
    frame.columns = [f"{i + 1} · {name}" for i, name in enumerate(frame.columns)]
    return frame, (f"{var} = {var}.copy(deep=False)\n"
                   f"{var}.columns = [f'{{i + 1}} · {{c}}' for i, c in enumerate({var}.columns)]\n")


def _code(text):
    return dedent(text).strip() + "\n"


def _numeric(dtype):
    return types.is_numeric_dtype(dtype) and not (
        types.is_bool_dtype(dtype) or types.is_complex_dtype(dtype)
    )


_SEED = _param("seed", "随机种子", 42)
_TEST = _param("test", "测试比例", 0.2, [0.15, 0.2, 0.25, 0.3, 0.4])
_NUMERIC = _code("""
    features = {{features}}
    if not features:
        raise ValueError('请至少选择一列数值特征。')
    X = df[features].astype(float).replace([np.inf, -np.inf], np.nan)
""")
_SCALED = _code("""
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import StandardScaler
    filled = SimpleImputer(strategy='median', keep_empty_features=True).fit_transform(X)
    Z = StandardScaler().fit_transform(filled)
""")
_MIXED = _code("""
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    target = {{target}}
    features = [c for c in {{features}} if c != target]
    if not features:
        raise ValueError('请至少选择一列不同于目标列的特征。')
    nums = df[features].select_dtypes(include='number').columns.tolist()
    cats = [c for c in features if c not in nums]
    def inputs(table):
        X = table[features].copy()
        X[nums] = X[nums].astype(float).replace([np.inf, -np.inf], np.nan)
        X[cats] = X[cats].astype('string').fillna('〈缺失〉')
        return X

    # 拆分后才拟合缺失值、缩放和类别编码，避免使用测试集的信息。
    prepare = ColumnTransformer([
        ('数值', make_pipeline(SimpleImputer(strategy='median', keep_empty_features=True), StandardScaler()), nums),
        ('类别', OneHotEncoder(handle_unknown='ignore', max_categories=24, sparse_output=False), cats)
    ])
""")
_REGRESSION = _code("""
    y = df[target].astype(float).replace([np.inf, -np.inf], np.nan).dropna()
    X = inputs(df.loc[np.isfinite(df[target].astype(float))])
""")
_CLASSIFICATION = _code("""
    y = df[target].dropna().astype(str)
    X = inputs(df.loc[df[target].notna()])
""")
_REG_SPLIT = _code("""
    from sklearn.model_selection import train_test_split
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size={{test}}, random_state={{seed}})
""")
_CLS_SPLIT = _code("""
    from sklearn.model_selection import train_test_split
    n_test = max(y.nunique(), round(len(y) * {{test}}))
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=n_test, stratify=y, random_state={{seed}})
""")
_PREDICT = _code("""
    model.fit(X_train, y_train)
    pred = model.predict(X_test)
    result = pd.DataFrame({'真实值': y_test.to_numpy(), '预测值': pred}, index=y_test.index)
    print(f'训练集 {len(y_train)} 行，测试集 {len(y_test)} 行。指标仅使用测试集。')
""")
_REG_METRICS = _code("""
    from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score
    mae = mean_absolute_error(y_test, pred)
    rmse = root_mean_squared_error(y_test, pred)
    r2 = r2_score(y_test, pred) if y_test.nunique() > 1 else np.nan
    print(f'MAE = {mae:.4g}，RMSE = {rmse:.4g}，R² = {r2:.4g}')
""")
_CLS_METRICS = _code("""
    from sklearn.metrics import accuracy_score, f1_score
    accuracy = accuracy_score(y_test, pred)
    f1 = f1_score(y_test, pred, average='macro', zero_division=0)
    print(f'准确率 = {accuracy:.2%}，宏平均 F1 = {f1:.4f}')
""")
_CONFUSION = _code("""
    from sklearn.metrics import ConfusionMatrixDisplay
    fig, ax = plt.subplots(figsize=(8, 4.8))
    ConfusionMatrixDisplay.from_predictions(
        y_test, pred, ax=ax, cmap='BuGn', colorbar=False, xticks_rotation=35,
        include_values=y.nunique() <= 12)
    _ = ax.set(xlabel='预测类别', ylabel='实际类别', title=f'测试集准确率 {accuracy:.2%} · 宏平均 F1 {f1:.3f}')
""")


class _Menu:
    def __init__(self, df, df2):
        self.df, self.setup = _schema(df, "df")
        self.second, self.setup2 = _schema(df2, "df2") if df2 is not None else (None, "")
        self.items = []
        self.nums, self.variable, self.text, self.cats = [], [], [], []
        self.reg_targets, self.cls_targets = [], []
        self.n = len(df)
        for c, dtype in self.df.dtypes.items():
            numeric = _numeric(dtype)
            a = self.df[c]
            if numeric:
                self.nums.append(c)
                values = a.astype(float).replace([np.inf, -np.inf], np.nan).dropna()
                if values.head(4096).nunique() > 1:
                    self.variable.append(c)
                    if len(values) >= 6:
                        self.reg_targets.append(c)
            elif types.is_bool_dtype(dtype) or types.is_string_dtype(dtype) or isinstance(dtype, pd.CategoricalDtype):
                if not a.notna().any():
                    continue
                self.text.append(c)
            else:
                continue
            # Exclude identifier-like fields from automatic classification.
            labels = a.dropna()
            if labels.head(4096).astype(str).nunique() > 24:
                continue
            counts = labels.astype(str).value_counts()
            if not numeric and 1 <= len(counts) <= 24:
                self.cats.append(c)
            if len(labels) >= 6 and 2 <= len(counts) <= 24 and counts.min() >= 2:
                self.cls_targets.append(c)
        self.features = self.nums + self.cats
        self.reg_targets = [c for c in self.reg_targets if any(f != c for f in self.features)]
        self.cls_targets = [c for c in self.cls_targets if any(f != c for f in self.features)]

    def add(self, uid, name, api, desc, body, *params, chart="table", heavy=False):
        prefix = self.setup + (self.setup2 if "inputs(df2)" in body else "")
        self.items.append(dict(id="ml_" + uid, name=name, group=self.group, api="sklearn." + api,
                               desc=desc, code=(prefix + body).strip(), params=list(params),
                               chart=chart, manual=heavy and self.n > 50000))

    def transform(self):
        self.group = "数据预处理"
        self.add("profile", "建模字段检查", "utils.multiclass.type_of_target",
                 "查看各列的有效行数、缺失和目标类型。建模时还需确认字段在预测时已经可用。", _code("""
            from sklearn.utils.multiclass import type_of_target
            rows = []
            for name, col in df.items():
                values = col.dropna()
                try:
                    kind = type_of_target(values) if len(values) else '空列'
                except (TypeError, ValueError):
                    kind = '需转换'
                rows.append([name, str(col.dtype), len(values), col.isna().sum(), kind])
            result = pd.DataFrame(rows, columns=['字段', '数据类型', '非空行数', '缺失行数', '目标类型'])
        """))
        if not self.n:
            return
        if self.nums:
            features = _features(self.nums)
            self.add("impute", "填充数值缺失", "impute.SimpleImputer",
                     "把无穷值当成缺失值，按各列统计量填充，全空列填 0。", _NUMERIC + _code("""
                from sklearn.impute import SimpleImputer
                result = df.copy()
                result[features] = SimpleImputer(strategy={{strategy}}, keep_empty_features=True).fit_transform(X)
            """), features, _param("strategy", "填充策略", "median", ["median", "mean", "most_frequent"]))
            for uid, name, method, args, params in [
                ("standard", "标准化", "StandardScaler", "", []),
                ("minmax", "最小最大缩放", "MinMaxScaler", "feature_range={{bounds}}",
                 [_param("bounds", "范围", (0, 1), [(0, 1), (-1, 1)])]),
                ("robust", "稳健缩放", "RobustScaler", "", []),
                ("maxabs", "最大绝对值缩放", "MaxAbsScaler", "", []),
                ("normalize", "按行归一化", "Normalizer", "norm={{norm}}",
                 [_param("norm", "范数", "l2", ["l2", "l1", "max"])]),
                ("quantile", "分位数变换", "QuantileTransformer",
                 "n_quantiles=min(100, len(X)), output_distribution={{dist}}, random_state=42",
                 [_param("dist", "分布", "uniform", ["uniform", "normal"])]),
            ]:
                self.add(uid, name, "preprocessing." + method,
                         "使用全表统计量变换所选数值列，其他列不变。做监督学习时可直接用模型按钮以避免信息泄漏。",
                         _NUMERIC + f"from sklearn.preprocessing import {method}\n"
                         "from sklearn.impute import SimpleImputer\n"
                         "X = SimpleImputer(strategy='median', keep_empty_features=True).fit_transform(X)\n"
                         f"result = df.copy()\nresult[features] = {method}({args}).fit_transform(X)",
                         features, *params)

        self.group = "特征工程"
        if self.text:
            options = self.text
            category = _param("col", "类别列", options[0], options)
            col = "values = df[{{col}}].astype('string').fillna('〈缺失〉')\n"
            self.add("onehot", "独热编码", "preprocessing.OneHotEncoder",
                     "将选中类别列展开为指示列，最多保留 32 个输出列。", col + _code("""
                from sklearn.preprocessing import OneHotEncoder
                encoder = OneHotEncoder(max_categories=32, sparse_output=False, dtype=int)
                x = encoder.fit_transform(values.to_frame())
                result = pd.DataFrame(x, columns=encoder.get_feature_names_out(), index=df.index)
            """), category)
            self.add("label", "类别编号", "preprocessing.LabelEncoder",
                     "将类别转换为从 0 开始的整数编号。编号不表示数值大小。", col + _code("""
                from sklearn.preprocessing import LabelEncoder
                result = pd.DataFrame({'原类别': values, '编号': LabelEncoder().fit_transform(values)})
            """), category)
            self.add("tfidf", "文本 TF-IDF", "feature_extraction.text.TfidfVectorizer",
                     "按单字及相邻双字提取文本权重，适用于中文。", col + _code("""
                from sklearn.feature_extraction.text import TfidfVectorizer
                vectorizer = TfidfVectorizer(analyzer='char', ngram_range=(1, 2), max_features={{limit}})
                values = values.where(values.str.strip().ne(''), '〈空白〉')
                matrix = vectorizer.fit_transform(values)
                result = pd.DataFrame(matrix.toarray(), columns=vectorizer.get_feature_names_out(), index=df.index)
            """), category, _param("limit", "最多特征数", 20))
        if self.nums:
            self.add("polynomial", "多项式与交互项", "preprocessing.PolynomialFeatures",
                     "生成原列、幂和交互项。为控制维度，限选 8 列以及 1 至 3 阶。", _NUMERIC + _code("""
                from sklearn.preprocessing import PolynomialFeatures
                degree = {{degree}}
                if len(features) > 8 or degree not in (1, 2, 3):
                    raise ValueError('请使用 1 至 3 阶，最多选 8 列。')
                poly = PolynomialFeatures(degree=degree, include_bias=False)
                matrix = poly.fit_transform(X.fillna(0))
                result = pd.DataFrame(matrix, index=df.index, columns=poly.get_feature_names_out())
            """), _features(self.nums, self.nums[:3]), _param("degree", "阶数", 2, [1, 2, 3]), heavy=True)
        if self.variable:
            self.add("bins", "连续特征分箱", "preprocessing.KBinsDiscretizer",
                     "给所选数值字段分箱，输出从 0 开始的分箱编号。", _NUMERIC + _code("""
                from sklearn.preprocessing import KBinsDiscretizer
                bins = KBinsDiscretizer(n_bins={{n_bins}}, strategy={{strategy}}, encode='ordinal', random_state=42)
                result = df.copy()
                result[features] = bins.fit_transform(X.fillna(X.median())).astype(int)
            """), _features(self.variable), _param("n_bins", "箱数", 4),
                     _param("strategy", "方法", "quantile", ["quantile", "uniform", "kmeans"]))

    def splits(self):
        if self.n < 2:
            return
        self.group = "训练与验证"
        self.add("split", "拆分训练集与测试集", "model_selection.train_test_split",
                 "按行随机划分，保留原表顺序并标记样本归属。可按新增列筛选和保存各子集。", _code("""
            from sklearn.model_selection import train_test_split
            train, test = train_test_split(np.arange(len(df)), test_size={{test}}, random_state={{seed}})
            result = df.copy()
            field = '样本集'
            while field in result:
                field += '_'
            result[field] = np.where(np.isin(np.arange(len(df)), test), '测试集', '训练集')
            print(f'训练集 {len(train)} 行，测试集 {len(test)} 行')
        """), _TEST, _SEED)
        self.add("kfold", "K 折划分", "model_selection.KFold",
                 "为每行标注轮到它作为验证样本的折号。", _code("""
            from sklearn.model_selection import KFold
            folds = KFold(n_splits={{folds}}, shuffle=True, random_state={{seed}})
            ids = np.zeros(len(df), dtype=int)
            for i, (_, test) in enumerate(folds.split(df), 1):
                ids[test] = i
            result = df.copy()
            field = '验证折号'
            while field in result:
                field += '_'
            result[field] = ids
        """), _param("folds", "折数", min(5, self.n)), _SEED)
        if self.n >= 3:
            self.add("time_split", "时间序列划分", "model_selection.TimeSeriesSplit",
                     "按现有顺序以前段训练、后段验证。请先按时间升序排列。行号从 0 开始。", _code("""
                from sklearn.model_selection import TimeSeriesSplit
                splits = TimeSeriesSplit(n_splits={{folds}}, gap={{gap}})
                result = pd.DataFrame([
                    [i, train[0], train[-1], test[0], test[-1]]
                    for i, (train, test) in enumerate(splits.split(df), 1)
                ], columns=['折号', '训练首行', '训练末行', '验证首行', '验证末行'])
            """), _param("folds", "折数", min(5, self.n - 1)), _param("gap", "间隔行数", 0))

    def supervised(self, regression):
        targets = self.reg_targets if regression else self.cls_targets
        if not targets:
            return
        # Prefer named targets over arbitrary feature columns.
        names = (["target", "y", "销售额", "金额", "收入", "价格"] if regression else
                 ["target", "label", "y", "类别", "标签", "品类", "地区"])
        first = next((c for c in names if c in targets), targets[-1])
        selected = [c for c in self.features if c != first][:8]
        params = [_param("target", "目标列", first, targets), _features(self.features, selected)]
        setup = _MIXED + (_REGRESSION if regression else _CLASSIFICATION)
        split = _REG_SPLIT if regression else _CLS_SPLIT
        metrics = _REG_METRICS if regression else _CLS_METRICS
        if regression:
            self.group = "回归模型"
            details = "预测数值，散点横轴为实际值、纵轴为预测值。"
            report = _code("""
                result['残差'] = y_test.to_numpy() - pred
            """)
            algorithms = [
                ("linear", "线性回归", "linear_model.LinearRegression", "", []),
                ("ridge", "岭回归", "linear_model.Ridge", "alpha={{alpha}}", [_param("alpha", "正则强度", 1.)]),
                ("lasso", "Lasso 回归", "linear_model.Lasso", "alpha={{alpha}}, max_iter=5000",
                 [_param("alpha", "正则强度", 0.1)]),
            ]
        else:
            self.group = "分类模型"
            details = "按类别分层拆分，生成混淆矩阵和逐行预测。"
            report = _CONFUSION
            algorithms = [
                ("logistic", "逻辑回归", "linear_model.LogisticRegression", "C={{C}}, max_iter=1000",
                 [_param("C", "正则强度倒数", 1.)]),
                ("naive_bayes", "高斯朴素贝叶斯", "naive_bayes.GaussianNB", "", []),
            ]
        suffix = "Regressor" if regression else "Classifier"
        task = "回归" if regression else "分类"
        kind = "reg" if regression else "cls"
        depth = _param("depth", "最大深度", 5)
        algorithms += [
            ("tree_" + kind, "决策树" + task, "tree.DecisionTree" + suffix,
             "max_depth={{depth}}, random_state={{seed}}", [depth]),
            ("forest_" + kind, "随机森林" + task, "ensemble.RandomForest" + suffix,
             "n_estimators={{trees}}, max_depth={{depth}}, random_state={{seed}}, n_jobs=1",
             [_param("trees", "树的数量", 50), depth]),
            ("knn_" + kind, "K 近邻" + task, "neighbors.KNeighbors" + suffix,
             "n_neighbors=min({{k}}, len(y_train))", [_param("k", "近邻数", 5)]),
            ("boost_" + kind, "梯度提升" + task, "ensemble.GradientBoosting" + suffix,
             "n_estimators={{trees}}, learning_rate={{rate}}, random_state={{seed}}",
             [_param("trees", "树的数量", 40), _param("rate", "学习率", 0.1)]),
        ]
        for uid, label, path, args, options in algorithms:
            module, cls = path.rsplit(".", 1)
            fit = f"from sklearn.{module} import {cls}\nmodel = make_pipeline(prepare, {cls}({args}))\n"
            self.add(uid, label, path, details + "只输出留出测试集。缺失目标行不参与训练，特征自动排除目标列。",
                     setup + split + fit + _PREDICT + metrics + report,
                     *params, _TEST, *options, _SEED, chart="scatter" if regression else "table", heavy=True)

        # Fit on the whole labeled main table only when the user expressly picks
        # the cross-table prediction operation. No accuracy claim for unseen rows.
        if self.second is not None and len(self.second):
            shared = [c for c in self.features if c in self.second.columns
                      and _numeric(self.df[c].dtype) == _numeric(self.second[c].dtype)]
            valid = [c for c in targets if any(x != c for x in shared)]
            if valid:
                target = first if first in valid else valid[0]
                feature_cols = [f for f in shared if f != target][:8]
                mod = "Ridge" if regression else "LogisticRegression"
                args = "" if regression else "max_iter=1000"
                self.add("predict_" + kind, task + "预测副表", "linear_model." + mod,
                         "用主表里目标非空的样本训练，给副表增加预测列。此步骤不评估模型表现。",
                         setup + f"from sklearn.linear_model import {mod}\n"
                         f"model = make_pipeline(prepare, {mod}({args})).fit(X, y)\n" + _code("""
                             result = df2.copy()
                             name = '预测_' + target
                             while name in result:
                                 name += '_'
                             result[name] = model.predict(inputs(df2))
                         """), _param("target", "目标列", target, valid), _features(shared, feature_cols),
                         heavy=True)

        self.group = "模型评估"
        baseline = ("from sklearn.linear_model import Ridge\nmodel = make_pipeline(prepare, Ridge())\n"
                    if regression else "from sklearn.linear_model import LogisticRegression\n"
                    "model = make_pipeline(prepare, LogisticRegression(max_iter=1000))\n")
        test = setup + split + baseline + _PREDICT + metrics
        if regression:
            self.add("reg_metrics", "回归指标", "metrics.mean_absolute_error",
                     "在留出测试集上评估岭回归。实际值恒定时 R² 无定义。", test + _code("""
                result = pd.DataFrame([{'MAE': mae, 'RMSE': rmse, 'R²': r2, '测试样本数': len(y_test)}])
            """), *params, _TEST, _SEED, heavy=True)
            self.add("reg_cv", "回归交叉验证", "model_selection.cross_val_score",
                     "用 K 折验证岭回归，各折均独立拟合预处理，平均绝对误差越小越好。",
                     setup + baseline + _code("""
                from sklearn.model_selection import KFold, cross_val_score
                cv = KFold(n_splits={{folds}}, shuffle=True, random_state={{seed}})
                errors = -cross_val_score(model, X, y, cv=cv, scoring='neg_mean_absolute_error', error_score='raise')
                result = pd.DataFrame({'验证折': [f'第 {i+1} 折' for i in range(len(errors))], 'MAE': errors})
                print(f'平均 MAE = {errors.mean():.4g}')
            """), *params, _param("folds", "折数", 5), _SEED, chart="bar", heavy=True)
            self.add("importance", "回归特征重要性", "inspection.permutation_importance",
                     "在留出测试集上逐列打乱，衡量岭回归平均绝对误差增加量。不能解释因果关系。",
                     test + _code("""
                from sklearn.inspection import permutation_importance
                scores = permutation_importance(model, X_test, y_test, scoring='neg_mean_absolute_error',
                                                n_repeats={{repeats}}, random_state={{seed}})
                result = pd.DataFrame({'特征': features, 'MAE 增量': scores.importances_mean,
                                       '标准差': scores.importances_std}).sort_values('MAE 增量', ascending=False)
            """), *params, _TEST, _param("repeats", "重复次数", 3), _SEED, chart="bar", heavy=True)
        else:
            self.add("cls_metrics", "分类评估报告", "metrics.precision_recall_fscore_support",
                     "在留出测试集上按类别汇总逻辑回归的精确率、召回率、F1 和样本数。", test + _code("""
                from sklearn.metrics import precision_recall_fscore_support
                labels = model.classes_
                p, r, f, n = precision_recall_fscore_support(y_test, pred, labels=labels, zero_division=0)
                result = pd.DataFrame({'类别': labels, '精确率': p, '召回率': r, 'F1': f, '样本数': n})
            """), *params, _TEST, _SEED, chart="bar", heavy=True)
            self.add("confusion", "混淆矩阵", "metrics.confusion_matrix",
                     "测试集上按真实类别行、预测类别列汇总逻辑回归结果。", test + _CONFUSION + _code("""
                from sklearn.metrics import confusion_matrix
                labels = model.classes_
                result = pd.DataFrame(confusion_matrix(y_test, pred, labels=labels),
                                      index=labels, columns=labels).rename_axis('真实类别')
            """), *params, _TEST, _SEED, heavy=True)
            self.add("cls_cv", "分类交叉验证", "model_selection.StratifiedKFold",
                     "按类别分层验证逻辑回归，实际折数不超过最小类别的样本数。", setup + baseline + _code("""
                from sklearn.model_selection import StratifiedKFold, cross_val_score
                k = min({{folds}}, y.value_counts().min())
                cv = StratifiedKFold(n_splits=k, shuffle=True, random_state={{seed}})
                scores = cross_val_score(model, X, y, cv=cv, scoring='accuracy', error_score='raise')
                result = pd.DataFrame({'验证折': [f'第 {i+1} 折' for i in range(k)], '准确率': scores})
                print(f'平均准确率 = {scores.mean():.2%}')
            """), *params, _param("folds", "折数", 5), _SEED, chart="bar", heavy=True)

    def unsupervised(self):
        if not self.variable:
            return
        numeric = _features(self.variable)
        prep = _NUMERIC + _SCALED
        self.group = "聚类分析"
        clusters = _param("clusters", "簇数", min(self.n, 3))
        algos = [
            ("kmeans", "K 均值聚类", "KMeans",
             "n_clusters={{clusters}}, n_init=5, random_state={{seed}}", [clusters, _SEED]),
            ("mini_kmeans", "小批量 K 均值", "MiniBatchKMeans",
             "n_clusters={{clusters}}, n_init=3, random_state={{seed}}", [clusters, _SEED]),
        ]
        if self.n <= 3000:
            algos += [
                ("dbscan", "密度聚类", "DBSCAN", "eps={{eps}}, min_samples={{minimum}}",
                 [_param("eps", "邻域半径", 0.4), _param("minimum", "最小样本数", 5)]),
                ("hierarchical", "层次聚类", "AgglomerativeClustering",
                 "n_clusters={{clusters}}", [clusters]),
            ]
        for uid, label, cls, args, params in algos:
            self.add(uid, label, "cluster." + cls,
                     "按选择的全部数值特征标准化后聚类。散点只展示前两列，密度聚类的 -1 表示噪声点。",
                     prep + f"from sklearn.cluster import {cls}\nmodel = {cls}({args})\n" + _code("""
                labels = model.fit_predict(Z)
                result = df.copy()
                field = '聚类标签'
                while field in result:
                    field += '_'
                result[field] = labels
                fig, ax = plt.subplots()
                x = filled[:, 0] if len(features) > 1 else np.arange(len(df))
                pts = ax.scatter(x, filled[:, min(1, len(features) - 1)], c=labels, s=18, alpha=0.7, cmap='viridis')
                ax.set(xlabel=features[0] if len(features) > 1 else '行号', ylabel=features[min(1, len(features) - 1)])
                fig.colorbar(pts, ax=ax, label='簇编号')
                print(result[field].value_counts().sort_index())
            """), numeric, *params, heavy=True)

        self.group = "降维分析"
        components = _param("dims", "维度", min(self.n, len(self.variable), 2))
        self.add("pca", "主成分分析", "decomposition.PCA", "标准化后提取主成分，输出各样本坐标及解释方差比例。",
                 prep + _code("""
            from sklearn.decomposition import PCA
            model = PCA(n_components=min({{dims}}, *Z.shape), random_state=42)
            coords = model.fit_transform(Z)
            result = pd.DataFrame(coords, columns=[f'PC{i+1}' for i in range(coords.shape[1])], index=df.index)
            print('解释方差比例', model.explained_variance_ratio_)
        """), numeric, components, chart="scatter", heavy=True)
        self.add("loadings", "主成分方向", "decomposition.PCA",
                 "各原始特征在主成分方向上的系数，保留正负方向。", prep + _code("""
            from sklearn.decomposition import PCA
            model = PCA(n_components=min({{dims}}, *Z.shape), random_state=42).fit(Z)
            result = pd.DataFrame(model.components_.T, columns=[f'PC{i+1}' for i in range(model.n_components_)])
            result.insert(0, '特征', features)
        """), numeric, components, chart="bar", heavy=True)
        if len(self.variable) >= 2:
            self.add("svd", "截断奇异值分解", "decomposition.TruncatedSVD",
                     "不做中心化，按选择的维度投影原始数值特征，缺失值填 0。", _NUMERIC + _code("""
                from sklearn.decomposition import TruncatedSVD
                model = TruncatedSVD(n_components=min({{dims}}, *X.shape), random_state={{seed}})
                coords = model.fit_transform(X.fillna(0))
                result = pd.DataFrame(coords, columns=[f'SVD{i+1}' for i in range(coords.shape[1])], index=df.index)
                print('解释方差比例', model.explained_variance_ratio_)
            """), numeric, components, _SEED, chart="scatter", heavy=True)

        self.group = "异常检测"
        ratio = _param("ratio", "预期异常比例", 0.05, [0.01, 0.05, 0.1, 0.2])
        isolation = _code("""
            from sklearn.ensemble import IsolationForest
            model = IsolationForest(contamination={{ratio}}, random_state={{seed}}, n_jobs=1)
            flags = model.fit_predict(Z)
            scores = -model.score_samples(Z)
        """)
        models = [("isolation", "孤立森林", "ensemble.IsolationForest", isolation, [_SEED])]
        if self.n <= 10000:
            lof = _code("""
                from sklearn.neighbors import LocalOutlierFactor
                model = LocalOutlierFactor(n_neighbors=min({{k}}, len(df)-1), contamination={{ratio}})
                flags = model.fit_predict(Z)
                scores = -model.negative_outlier_factor_
            """)
            models.append(("lof", "局部异常因子", "neighbors.LocalOutlierFactor", lof,
                           [_param("k", "邻居数", min(20, self.n - 1))]))
        for uid, name, path, classify, params in models:
            self.add(uid, name, path, "分数越高越异常。返回原表和判定列，异常比例是模型参数，不代表实际出错率。",
                     prep + classify + _code("""
                result = df.copy()
                for name, values in [('异常分数', scores), ('异常标记', flags == -1)]:
                    while name in result:
                        name += '_'
                    result[name] = values
                fig, ax = plt.subplots()
                ax.scatter(np.arange(len(df)), scores, s=15, c=np.where(flags == -1, '#dd684f', '#049c7f'))
                _ = ax.set(xlabel='行号', ylabel='异常分数', title=f'共 {(flags == -1).sum()} 个异常样本')
            """), numeric, ratio, *params, heavy=True)


def recipes(df, df2=None):
    """Create a searchable menu without eagerly importing scikit-learn."""
    menu = _Menu(df, df2)
    menu.transform()
    menu.splits()
    menu.supervised(regression=True)
    menu.supervised(regression=False)
    menu.unsupervised()
    return menu.items
