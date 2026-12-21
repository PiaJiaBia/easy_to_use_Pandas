"""Package selectors and editable examples for installed scientific Python libraries."""
from __future__ import annotations

import importlib
from importlib import metadata
import inspect
import keyword
import re
import types
import warnings
from functools import lru_cache

import numpy as np
import pandas as pd

# The request chooses one fixed package, never an arbitrary import path.
PACKAGES = {
    "pandas": ("pandas", "pandas", "catalog"),
    "numpy": ("NumPy", "numpy", "numpy_tools"),
    "scipy": ("SciPy", "scipy", "scipy_tools"),
    "sklearn": ("scikit-learn", "scikit-learn", "ml_tools"),
}

_MODULES = {
    "numpy": "linalg fft random polynomial strings char ma rec lib.scimath",
    "scipy": (
        "stats stats.contingency stats.mstats stats.qmc stats.sampling "
        "optimize interpolate integrate differentiate signal signal.windows "
        "spatial spatial.distance spatial.transform ndimage special linalg fft fftpack "
        "cluster.hierarchy cluster.vq constants sparse sparse.csgraph sparse.linalg io datasets"
    ),
    "sklearn": (
        "preprocessing impute model_selection metrics metrics.cluster metrics.pairwise "
        "linear_model ensemble tree svm neighbors naive_bayes discriminant_analysis "
        "cluster mixture decomposition manifold feature_selection feature_extraction "
        "feature_extraction.text feature_extraction.image pipeline compose "
        "calibration cross_decomposition dummy gaussian_process gaussian_process.kernels "
        "inspection isotonic kernel_approximation kernel_ridge multiclass multioutput "
        "neural_network random_projection semi_supervised covariance datasets "
        "frozen callback utils.multiclass"
    ),
}


@lru_cache(maxsize=1)
def package_info():
    result = {}
    for key, (label, distribution, _) in PACKAGES.items():
        try:
            version = metadata.version(distribution)
        except metadata.PackageNotFoundError:
            version = None
        result[key] = dict(label=label, version=version)
    return result


def _signature(obj):
    try:
        sig = inspect.signature(obj)
        params = list(sig.parameters.values())
        if params and params[0].name in ("self", "cls"):
            params.pop(0)
        text = str(sig.replace(parameters=[p.replace(annotation=p.empty) for p in params],
                               return_annotation=sig.empty))
        required = [(p.name, p.kind == p.KEYWORD_ONLY) for p in params
                    if p.default is p.empty and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
        return text[:1600], required
    except (TypeError, ValueError, AttributeError):
        if isinstance(obj, np.ufunc):
            args = [("x" if obj.nin == 1 else f"x{i+1}", False) for i in range(obj.nin)]
            return "(" + ", ".join(k for k, _ in args) + ")", args
        return "", []


def _description(obj, api):
    doc = getattr(obj, "__doc__", "") or ""
    if not isinstance(doc, str):
        return api
    for paragraph in re.split(r"\n\s*\n", doc.strip()[:1600]):
        summary = " ".join(paragraph.split())
        if summary and not summary.startswith(getattr(obj, "__name__", " ") + "("):
            return summary[:260]
    return api


@lru_cache(maxsize=3)
def _entries(key):
    """Discover public functions and classes without executing their examples."""
    entries = []
    modules = [key, *(key + "." + m for m in _MODULES[key].split())]
    if key == "numpy":
        modules.extend(["numpy.ndarray", "numpy.random.Generator"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for module in modules:
            try:
                if module == "numpy.ndarray":
                    owner = np.ndarray
                elif module == "numpy.random.Generator":
                    owner = np.random.Generator
                else:
                    owner = importlib.import_module(module)
            except ImportError:
                if module == key:
                    raise
                continue
            names = getattr(owner, "__all__", None) or dir(owner)
            for name in sorted(set(names), key=str.lower):
                if name.startswith("_") or not name.isidentifier() or keyword.iskeyword(name):
                    continue
                if name in ("test", "show_config", "show_versions"):
                    continue
                try:
                    obj = getattr(owner, name)
                except (AttributeError, ImportError):
                    continue
                if isinstance(obj, types.ModuleType):
                    continue
                if inspect.isclass(obj) and issubclass(obj, BaseException):
                    continue
                prop = not callable(obj)
                if prop and not (inspect.isclass(owner) or isinstance(obj, (str, int, float, complex))):
                    continue
                api = module + "." + name
                signature, required = ("", []) if prop else _signature(obj)
                entries.append((module, name, signature, required, prop, _description(obj, api)))
                if module == "scipy.stats" and not inspect.isclass(obj) and hasattr(obj, "numargs"):
                    for method in ("pdf", "pmf", "cdf", "ppf", "sf", "rvs", "mean", "std", "interval"):
                        # A distribution instance exposes useful methods one level
                        # below its exported name (e.g. scipy.stats.norm.cdf).
                        func = getattr(obj, method, None)
                        if callable(func):
                            sig, args = _signature(func)
                            entries.append((api, method, sig, args, False,
                                            _description(func, api + "." + method)))
    return entries


# Only known, read-only transforms get automatic generic examples. Many functions
# with similar signatures mutate input arrays, access files or allocate from sizes.
_UNARY = {
    "numpy": """
        abs absolute fabs sign negative positive square sqrt cbrt reciprocal exp exp2 expm1
        log log2 log10 log1p sin cos tan sinh cosh tanh radians degrees deg2rad rad2deg
        arctan arcsinh floor ceil trunc rint round around fix spacing isfinite isnan isinf
        isneginf isposinf signbit logical_not nan_to_num sort argsort unique diff gradient
        cumsum cumprod nancumsum nancumprod cumulative_sum cumulative_prod
        flip flipud flatnonzero real imag real_if_close angle conj conjugate copy
        squeeze ravel asarray atleast_1d atleast_2d
    """,
    "numpy.fft": "fft ifft rfft irfft fftshift ifftshift",
    "scipy.fft": "fft ifft rfft irfft dct idct dst idst fftshift ifftshift",
    "scipy.fftpack": "fft ifft rfft irfft dct idct dst idst",
    "scipy.special": """erf erfc erfcx erfi expit log_expit ndtr log_ndtr cbrt exp10 exp2 cosm1
        sindg cosdg tandg sinc i0e i1e j0 j1 y0 y1 k0e k1e gammasgn gammaln
        digamma entr softmax log_softmax log1p expm1""",
    "scipy.stats": "zscore rankdata",
    "scipy.signal": "detrend hilbert medfilt",
}
_REDUCE = {
    "numpy": """mean std var median min max sum prod ptp amin amax argmax argmin average
        all any count_nonzero nansum nanmean nanmedian nanstd nanvar nanprod nanmax
        nanmin nanargmin nanargmax size ndim""",
    "numpy.linalg": "norm vector_norm",
    "scipy.linalg": "norm",
    "scipy.stats": "sem skew kurtosis variation median_abs_deviation iqr gmean hmean tmean tstd tvar",
    "scipy.special": "logsumexp",
}
_PAIR = {
    "numpy": """add subtract multiply divide true_divide floor_divide remainder mod fmod
        maximum minimum fmax fmin hypot arctan2 copysign logaddexp logaddexp2
        greater greater_equal less less_equal equal not_equal logical_and logical_or logical_xor
        isclose""",
    "scipy.special": "xlogy xlog1py rel_entr kl_div",
}


def _numeric_parameters(df):
    options = []
    for i, dtype in enumerate(df.dtypes):
        if (pd.api.types.is_numeric_dtype(dtype) and not pd.api.types.is_complex_dtype(dtype)
                and not pd.api.types.is_bool_dtype(dtype)):
            label = str(df.columns[i])
            options.append(dict(label=label, value=str(i)))
    if not options:
        return []
    return [dict(key=key, label=label, value=options[i % len(options)]["value"],
                 **({"options": options} if len(options) <= 60 else {}))
            for i, (key, label) in enumerate([("column", "数据列"), ("other", "对比列")])]


def _automatic(module, name, params):
    if not params:
        return
    pair = name in _PAIR.get(module, "").split()
    reduce = name in _REDUCE.get(module, "").split()
    if not pair and not reduce and name not in _UNARY.get(module, "").split():
        return
    alias = "np" if module.startswith("numpy") else "fn"
    action = module.replace("numpy", "np") + "." + name if alias == "np" else "fn." + name
    intro = "" if alias == "np" else f"import {module} as fn\n"
    fields = ["{{column}}", "{{other}}"] if pair else ["{{column}}"]
    code = (intro + "a = df.iloc[:, [" + ", ".join(fields) + "]]\n"
            "a = a.replace([np.inf, -np.inf], np.nan).dropna()\n"
            "x = a.iloc[:, 0].to_numpy(dtype=float)\n")
    if pair:
        code += "y = a.iloc[:, 1].to_numpy(dtype=float)\n"
    code += "v = " + action + ("(x, y)\n" if pair else "(x)\n")
    if reduce:
        code += f"result = pd.DataFrame({{'{name}': [v]}})"
    else:
        code += ("result = pd.DataFrame({'实部': v.real, '虚部': v.imag})"
                 if name in ("fft", "ifft", "rfft", "hilbert") else
                 f"result = pd.DataFrame({{'{name}': np.ravel(v)}})")
    return dict(code=code, params=params[:len(fields)], manual=False, chart="table" if reduce else "line")


def _manual(module, name, required, prop):
    """Editable scaffolding for operations which need a user's choice of input."""
    intro = ""
    if module == "numpy.ndarray":
        intro = "x = df.select_dtypes(include='number').to_numpy()\n"
        base = "x"
    elif module == "numpy.random.Generator":
        intro = "rng = np.random.default_rng(42)\n"
        base = "rng"
    elif module.startswith("numpy"):
        base = module.replace("numpy", "np", 1)
    elif module.startswith("scipy.stats."):
        intro = "import scipy.stats\n"
        base = module
    else:
        intro = f"import {module}\n"
        base = module
    params, fields = [], []
    for k, kw in required:
        value = "..."
        if k in ("a", "x", "x1", "x2", "X", "data", "array", "arr", "input", "samples"):
            value = "df.select_dtypes(include='number').to_numpy()"
        params.append(dict(key=k, label=k, value=value))
        fields.append((k + "=" if kw else "") + "{{" + k + "}}")
    suffix = "" if prop else "(" + ", ".join(fields) + ")"
    return dict(code=intro+"result = "+base+"."+name+suffix, manual=True, params=params, chart="table")


def package_catalog(key, df, df2=None):
    if key not in _MODULES:
        raise ValueError("请选择 NumPy、SciPy 或 scikit-learn。")
    label, dist, provider = PACKAGES[key]
    if not package_info()[key]["version"]:
        raise ValueError(f"未安装 {label}，请在当前 Python 环境安装 {dist}。")
    recipes = importlib.import_module(provider).recipes(df, df2)
    templates = {}
    for item in recipes:
        templates.setdefault(item["api"], item)
    params = _numeric_parameters(df)
    items = []
    for module, name, signature, required, prop, desc in _entries(key):
        api = module + "." + name
        recipe = templates.get(api)
        if recipe:
            template = dict(recipe, label=recipe["name"])
        else:
            template = _automatic(module, name, params) or _manual(module, name, required, prop)
        items.append(dict(template, id="api_" + api.replace(".", "_"), group=module, api=api,
                          name=name, desc=template.get("desc", desc), signature=signature))
    return dict(recipes=recipes, library=items)
