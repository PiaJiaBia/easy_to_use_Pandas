"""Searchable templates for the installed pandas public API.

Inspect classes, never individual frames: user column names are not API entries.
Each template is independent. Only literal parameter slots are interpolated;
the editor remains the source of truth and accepts additional keyword arguments.
"""

import ast
import inspect
import re
import warnings
from functools import lru_cache

import pandas as pd


def _names(owner):
    return sorted(n for n in dir(owner) if not n.startswith('_'))


def _doc(member, fallback):
    doc = getattr(member, '__doc__', '') or ''
    if not isinstance(doc, str) or not doc.strip():
        return fallback
    title = re.split(r'\n\s*\n', doc.strip(), 1)[0]
    return ' '.join(title.split())[:155]


@lru_cache(maxsize=4096)
def _signature(obj):
    try:
        params = list(inspect.signature(obj).parameters.values())
    except (TypeError, ValueError):
        return '', ()
    if params and params[0].name == 'self':
        params.pop(0)
    shortened = [p.replace(annotation=p.empty) for p in params]
    return str(inspect.Signature(shortened)), tuple(params)


@lru_cache(maxsize=1024)
def _parse(text):
    """Split Python argument examples without losing expressions or quoted commas."""
    expr = 'f(' + text + ')'
    tree = ast.parse(expr, mode='eval').body
    return ([(None, ast.get_source_segment(expr, arg)) for arg in tree.args]
            + [(kw.arg, ast.get_source_segment(expr, kw.value)) for kw in tree.keywords])


def _slots(args, params):
    values, codes = [], []
    for i, (keyword, value) in enumerate(_parse(args)):
        key = keyword or (params[i].name if i < len(params) else f'arg{i+1}')
        if key in ('args', 'kwargs') or any(p['key'] == key for p in values):
            key = f'arg{i+1}'
        values.append(dict(key=key, label=key, value=value))
        codes.append((keyword + '=' if keyword else '') + '{{' + key + '}}')
    return ', '.join(codes), values


def _spec(group, owner, name, base, args=None, *, setup='', suffix='', wrap='{}',
          manual=False, index=False, prop=False, code=None, desc=None):
    """Default to manual mode whenever a callable requires an unrecognised argument."""
    raw = inspect.getattr_static(owner, name, None)
    if inspect.isclass(owner) and isinstance(raw, (classmethod, staticmethod)):
        raw = getattr(owner, name)
    api = group + '.' + name
    call = callable(raw) and not prop
    sig, pars = _signature(raw) if call or inspect.isclass(raw) else ('', ())
    if args is None and call and code is None:
        required = [p for p in pars if p.default is p.empty and p.kind
                    not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
        if required:
            args = ', '.join((p.name + '=' if p.kind == p.KEYWORD_ONLY else '') + '...'
                             for p in required)
            manual = True
    argtext, slots = _slots(args or '', pars)
    if code is None:
        expr = base + '.' + name
        if index:
            expr += '[' + argtext + ']'
        elif call or args is not None:
            expr += '(' + argtext + ')'
        code = 'result = ' + wrap.replace('{}', expr + suffix)
    else:
        code = code.replace('$ARGS', argtext)
    template = setup + code
    limitation = _unsupported(group, name)
    if limitation:
        desc = limitation
        template = '# ' + limitation + '\n' + template
        manual = True
    return dict(id='api_' + api.replace('.', '_'), group=group, name=name, api=api,
                desc=desc or _doc(raw, api), signature=sig, code=template,
                params=slots, manual=manual)


# dir(type) also returns interfaces inherited from base classes that pandas
# explicitly rejects for particular dtypes. Keep these discoverable and label
# their limitations instead of executing a call known to fail on selection.
_UNAVAILABLE = {
    'MultiIndex': 'all any array asof asof_locs diff fillna hasnans infer_objects isna isnull notna notnull putmask round where',
    'CategoricalIndex': 'all any diff',
    'DatetimeIndex': 'all any',
    'PeriodIndex': 'all any mean',
    'IntervalIndex': 'all any asof diff',
    'arrays.StringArray': 'interpolate kurt mean median prod sem skew std var',
    'arrays.ArrowStringArray': 'interpolate all any reshape round',
    'arrays.ArrowExtensionArray': 'reshape',
    'arrays.DatetimeArray': 'all any',
    'arrays.PeriodArray': 'interpolate inferred_freq mean',
    'NaTType': ('astimezone combine ctime dst fromisocalendar fromisoformat fromordinal fromtimestamp '
                'isocalendar strftime strptime time timestamp timetuple timetz toordinal tzname '
                'utcfromtimestamp utcnow utcoffset utctimetuple'),
    'Timestamp': 'strptime',
    'arrays.BooleanArray': 'interpolate',
    'Categorical': 'interpolate',
    'arrays.IntervalArray': 'interpolate',
    'arrays.SparseArray': 'interpolate',
    'FrozenList': 'append extend insert pop remove sort reverse clear',
    'pd.api.indexers.BaseIndexer': 'get_window_bounds',
}


def _unsupported(group, name):
    if name in _UNAVAILABLE.get(group, '').split():
        if group == 'pd.api.indexers.BaseIndexer':
            return '这是抽象接口。请使用 FixedForwardWindowIndexer 或自行实现窗口边界。'
        if group == 'Timestamp':
            return '此方法尚未实现。解析日期可使用 pd.to_datetime(value, format=...)。'
        return f'pandas 对 {group} 不支持 {name}，请先转换为支持该操作的类型。'
    if group == 'DateOffset' or group.startswith('offsets.'):
        cls = group.rsplit('.', 1)[-1]
        if cls in ('BaseOffset', 'Tick'):
            return '这是基类。请将示例中的偏移量替换为具体的类型，如 Day。'
        if name == 'nanos' and not issubclass(getattr(pd.offsets, cls), pd.offsets.Tick):
            return '非固定时长没有确定的纳秒数。请改用 Day、Hour 等固定偏移量。'
        if (name.startswith('is_') and name != 'is_on_offset') or name in ('name', 'rule_code'):
            if cls in ('DateOffset', 'Easter') or (name.startswith('is_') and cls in ('CustomBusinessDay', 'CDay')):
                return f'该日期偏移量不支持 {name}，请先选择其他偏移类型。'


# Replaced at bind time. Column labels always appear as quoted Python literals
# or positional references; they are never inserted as executable identifiers.
_NUM = "s = df[_NUM_]\n"
_TEXT = "s = df[_TXT_].astype('string')\n"
_FRAME = "x = df.select_dtypes(include='number')\n"
_DATE = "s = pd.to_datetime(df[_DATE_], errors='coerce')\n"
_TIME = "x = df[_NUM_].copy()\nx.index = pd.date_range('2025-01-01', periods=len(x), freq='h')\n"
_MULTI = "x = df.copy()\nx.index = pd.MultiIndex.from_arrays([df[_TXT_], range(len(df))])\n"
_PLOT = _FRAME + "x = x.head(100)\n"
_RNG = "pd.date_range('2025-01-01', periods=6)"
_INTERVAL = "pd.interval_range(start=0, periods=5)"
_LIST = "pd.Series([[1, 2], [3, 4]], dtype=pd.ArrowDtype(pa.list_(pa.int64())))"
_STRUCT = "pd.Series([dict(a=1), dict(a=2)], dtype=pd.ArrowDtype(pa.struct([('a', pa.int64())])))"
_EXTERNAL = set("""to_clipboard to_excel to_feather to_hdf to_iceberg to_orc to_parquet
to_pickle to_sql to_stata to_xarray to_xml register reset_option set_eng_float_format
set_option show_versions test register_matplotlib_converters deregister_matplotlib_converters
ExcelFile ExcelWriter HDFStore read_clipboard from_custom_template""".split())


# ----- Top-level pandas functions, constructors and public namespaces -----

_ROOT = {
    'ArrowDtype': 'pa.int64()', 'Categorical': 'df[_TXT_]', 'CategoricalIndex': 'df[_TXT_]',
    'DataFrame': 'df.head()', 'DateOffset': 'days=1', 'DatetimeIndex': _RNG,
    'DatetimeTZDtype': "tz='UTC'", 'ExcelFile': "'input.xlsx'", 'ExcelWriter': "'result.xlsx'",
    'Flags': 'df, allows_duplicate_labels=True', 'Grouper': 'key=_TXT_',
    'HDFStore': "'input.h5', mode='r'", 'Index': 'df[_TXT_]', 'Interval': '0, 5',
    'IntervalIndex': _INTERVAL, 'MultiIndex': "levels=[['A','B'], [1,2]], codes=[[0,1], [0,1]]",
    'NamedAgg': "column=_NUM_, aggfunc='sum'", 'Period': "'2025-01', freq='M'",
    'PeriodDtype': "'M'", 'PeriodIndex': f"{_RNG}, freq='D'", 'RangeIndex': '0, len(df)',
    'Series': 'df[_NUM_]', 'Timedelta': "'1 day 2 hours'", 'TimedeltaIndex': "['1 day', '2 days']",
    'Timestamp': "'2025-01-01'", 'array': 'df[_NUM_]', 'col': '_TXT_',
    'concat': '[_LEFT_, _RIGHT_], ignore_index=True',
    'crosstab': 'df[_TXT_].head(100), df[_ALT_].head(100)',
    'cut': 'df[_NUM_], bins=4', 'date_range': "'2025-01-01', periods=7, freq='D'",
    'bdate_range': "'2025-01-01', periods=5", 'describe_option': "'display.max_rows'",
    'eval': "'df.shape[0] + 1', engine='python'", 'factorize': 'df[_TXT_]',
    'from_dummies': "pd.get_dummies(df[_TXT_].head(100), dummy_na=True)",
    'get_dummies': 'df[_TXT_].head(100)', 'get_option': "'display.max_rows'",
    'infer_freq': _RNG, 'interval_range': 'start=0, end=10, periods=5',
    'isna': 'df', 'isnull': 'df', 'notna': 'df', 'notnull': 'df',
    'json_normalize': "df.head().to_dict('records')",
    'lreshape': "pd.DataFrame(dict(a=[1], b=[2])), {'value': ['a', 'b']}",
    'melt': 'df, id_vars=[_TXT_]',
    'merge': 'df, _MERGE_, left_index=True, right_index=True',
    'merge_ordered': "pd.DataFrame({'a': [1, 3]}), pd.DataFrame({'a': [2, 3]}), on='a'",
    'merge_asof': "pd.DataFrame({'a': [1, 3]}), pd.DataFrame({'a': [2, 3]}), on='a'",
    'option_context': "'display.max_rows', 20", 'period_range': "'2025-01', periods=6, freq='M'",
    'pivot': 'df.head(100).reset_index(drop=True), columns=_TXT_, values=_NUM_',
    'pivot_table': "df, index=_TXT_, values=_NUM_, aggfunc='sum'",
    'qcut': "df[_NUM_], q=4, duplicates='drop'", 'reset_option': "'display.max_rows'",
    'set_option': "'display.max_rows', 20", 'timedelta_range': "start='0h', periods=5, freq='h'",
    'to_datetime': "df[_DATE_], errors='coerce'", 'to_numeric': "df[_NUM_], errors='coerce'",
    'to_pickle': "df, 'result.pkl'", 'to_timedelta': "df[_NUM_], unit='s'",
    'unique': 'df[_TXT_]',
    'wide_to_long': "pd.DataFrame(dict(id=[1], A1=[2], A2=[3])), stubnames='A', i='id', j='n'",
}
_ROOT.update({'read_' + name: repr('input.' + ext) for name, ext in (
    ('csv', 'csv'), ('excel', 'xlsx'), ('feather', 'feather'), ('fwf', 'txt'), ('hdf', 'h5'),
    ('html', 'html'), ('json', 'json'), ('orc', 'orc'), ('parquet', 'parquet'),
    ('pickle', 'pkl'), ('sas', 'sas7bdat'), ('spss', 'sav'), ('stata', 'dta'),
    ('table', 'tsv'), ('xml', 'xml'))})
_ROOT.update(read_iceberg="'namespace.table'", read_sql="'SELECT * FROM data', con=...",
             read_sql_query="'SELECT * FROM data', con=...", read_sql_table="'data', con=...")


def _modules():
    import pandas.tseries.holiday as holidays
    from pandas.tseries import frequencies

    for owner, group in [(pd, 'pd'), (pd.io.api, 'pd.io.api'), (pd.io.excel, 'pd.io.excel'),
                         (pd.io.sas, 'pd.io.sas'), (pd.io.parsers, 'pd.io.parsers')]:
        for name in sorted(owner.__all__):
            obj = getattr(owner, name)
            if inspect.ismodule(obj):
                yield _spec(group, owner, name, group, prop=True, code=f'result = {group}.{name}',
                            desc=f'{group}.{name} 命名空间')
                continue
            opts = dict(setup='import pyarrow as pa\n' if name == 'ArrowDtype' else '',
                        manual=name in _EXTERNAL or name.startswith('read_') or name in ('TextFileReader', 'TextParser'))
            if name == 'IndexSlice':
                opts['code'] = 'result = df.loc[pd.IndexSlice[:], :]'
            if name == 'option_context':
                opts['code'] = 'with pd.option_context($ARGS):\n    result = df.head()'
            if name == 'options':
                opts['code'] = 'result = pd.options.display.max_rows'
            yield _spec(group, owner, name, group, _ROOT.get(name), **opts)
    for name in pd.api.__all__:
        yield _spec('pd.api', pd.api, name, 'pd.api', prop=True,
                    code=f'result = pd.api.{name}.__all__', desc=f'列出 pd.api.{name} 中的接口')
    for name in pd.errors.__all__:
        yield _spec('pd.errors', pd.errors, name, 'pd.errors', prop=True)
    for name in pd.offsets.__all__:
        yield _spec('pd.offsets', pd.offsets, name, 'pd.offsets', '' if name in ('Tick', 'BaseOffset') else 'n=1')
    for name in _names(pd.api.types):
        arg = {'is_dtype_equal': 'df[_NUM_].dtype, df[_TXT_].dtype',
               'union_categoricals': '[pd.Categorical(df[_TXT_])]',
               'pandas_dtype': "'int64'"}.get(name)
        if name.startswith('is_') or name == 'infer_dtype':
            arg = arg or ('df[_NUM_].dtype' if name.endswith('_dtype') and name.startswith('is_') else 'df[_NUM_]')
        yield _spec('pd.api.types', pd.api.types, name, 'pd.api.types', arg or _ROOT.get(name))

    groups = (
        (pd.api.extensions, 'pd.api.extensions', {'take': 'df[_NUM_].to_numpy(), [0]'}),
        (pd.api.interchange, 'pd.api.interchange', {'from_dataframe': 'df'}),
        (pd.api.typing, 'pd.api.typing', {}), (pd.api.executors, 'pd.api.executors', {}),
        (pd.api.indexers, 'pd.api.indexers', {
            'check_array_indexer': 'df.index, [0]', 'FixedForwardWindowIndexer': 'window_size=3',
            'VariableOffsetWindowIndexer': f'index={_RNG}, offset=pd.offsets.BDay(1)'}),
        (pd.arrays, 'pd.arrays', {
            'ArrowExtensionArray': 'pa.array([1, 2])', 'ArrowStringArray': "pa.array(['a', 'b'])",
            'BooleanArray': 'np.array([True, False]), np.array([False, True])',
            'Categorical': 'df[_TXT_]', 'DatetimeArray': _RNG,
            'FloatingArray': 'np.array([1., 2.]), np.array([False, False])',
            'IntegerArray': 'np.array([1, 2]), np.array([False, False])',
            'IntervalArray': _INTERVAL, 'NumpyExtensionArray': 'df[_NUM_].to_numpy()',
            'PeriodArray': "pd.period_range('2025-01', periods=3, freq='M')",
            'SparseArray': 'df[_NUM_]', 'StringArray': 'df[_TXT_].astype(str).to_numpy(dtype=object)',
            'TimedeltaArray': "pd.timedelta_range('1 day', periods=5)"}),
        (pd.testing, 'pd.testing', {'assert_extension_array_equal': 'df[_NUM_].array, df[_NUM_].array',
                                  'assert_frame_equal': 'df, df.copy()', 'assert_index_equal': 'df.index, df.index',
                                  'assert_series_equal': 'df[_NUM_], df[_NUM_].copy()'}),
        (pd.util, 'pd.util', {'hash_pandas_object': 'df', 'hash_array': 'df[_NUM_].to_numpy()'}),
        (pd.io.json, 'pd.io.json', {'read_json': "'input.json'", 'to_json': 'None, df',
                                    'build_table_schema': 'df', 'ujson_dumps': "df.head().to_dict('records')",
                                    'ujson_loads': """'{"a": 1}'"""}),
        (pd.tseries.api, 'pd.tseries.api', {'guess_datetime_format': "'2025-01-01'", 'infer_freq': _RNG}),
        (frequencies, 'pd.tseries.frequencies', {'get_period_alias': "'ME'", 'infer_freq': _RNG,
                                               'is_subperiod': "'D', 'M'", 'is_superperiod': "'M', 'D'",
                                               'to_offset': "'2h'"}),
    )
    for owner, group, examples in groups:
        for name in sorted(getattr(owner, '__all__', examples)):
            obj = getattr(owner, name)
            manual = name.startswith(('read_', 'register'))
            cls = (inspect.isclass(obj) or name == 'NoDefault') and name not in examples
            setup = 'import pyarrow as pa\n' if owner is pd.arrays and name.startswith('Arrow') else ''
            if owner is pd.arrays and name in ('DatetimeArray', 'TimedeltaArray'):
                yield _spec(group, owner, name, group, examples[name],
                            code=f'# 通过 pd.array 创建 {name}\nresult = pd.array($ARGS)')
                continue
            yield _spec(group, owner, name, group, examples.get(name), prop=cls, manual=manual, setup=setup,
                        wrap='({}, "检查通过")[1]' if owner is pd.testing else '{}')
    names = set(holidays.__all__) | {n for n in _names(holidays)
                                    if inspect.getmodule(getattr(holidays, n)) == holidays}
    for name in sorted(names):
        member = getattr(holidays, name)
        args = {'get_calendar': "'USFederalHolidayCalendar'", 'Holiday': "'New Year', month=1, day=1",
                'register': 'h.USFederalHolidayCalendar',
                'HolidayCalendarFactory': "'MyCalendar', h.AbstractHolidayCalendar, h.USFederalHolidayCalendar"}.get(name)
        if inspect.isfunction(member) and args is None:
            args = "pd.Timestamp('2025-01-01')"
        yield _spec('pd.tseries.holiday', holidays, name, 'h', args,
                    setup='import pandas.tseries.holiday as h\n',
                    manual=name in ('register', 'HolidayCalendarFactory'),
                    prop=len(name) == 2 or name == 'HolidayCalendarMetaClass')
    for group in ('Holiday', 'AbstractHolidayCalendar', 'USFederalHolidayCalendar'):
        owner = getattr(holidays, group)
        for name in _names(owner):
            args = {'dates': "'2025-01-01', '2025-12-31'", 'holidays': "'2025-01-01', '2025-12-31'",
                    'rule_from_name': "'Christmas Day'", 'merge': 'h.USFederalHolidayCalendar()',
                    'merge_class': 'h.AbstractHolidayCalendar, h.USFederalHolidayCalendar'}.get(name)
            cal = 'h.GoodFriday' if group == 'Holiday' else f'h.{group}()'
            yield _spec(group, owner, name, cal, args, setup='import pandas.tseries.holiday as h\n')
    for name in pd.plotting.__all__:
        args = {'andrews_curves': 'x, "label"', 'autocorrelation_plot': 's.head(100)',
                'bootstrap_plot': 's.head(100), size=min(5, len(s))', 'boxplot': 'x', 'boxplot_frame': 'x',
                'boxplot_frame_groupby': 'x.groupby(x.index % 2)', 'hist_frame': 'x', 'hist_series': 's.head(100)',
                'lag_plot': 's.head(100)', 'parallel_coordinates': 'x, "label"', 'radviz': 'x, "label"',
                'scatter_matrix': 'x.iloc[:, :4]', 'table': 'plt.gca(), df.head()', 'PlotAccessor': 'df'}.get(name)
        prep = _NUM + _PLOT + 'x = x.reset_index(drop=True)\n' if args else ''
        if name in ('andrews_curves', 'parallel_coordinates', 'radviz'):
            prep += 'x["label"] = x.index % 3\n'
        if name == 'table':
            prep += 'import matplotlib.pyplot as plt\n'
        yield _spec('pd.plotting', pd.plotting, name, 'pd.plotting', args,
                    setup=prep, manual=name in _EXTERNAL)


def _options(node, group='pd.options'):
    for name in _names(node):
        value = getattr(node, name)
        if type(value) is type(node):
            yield from _options(value, group + '.' + name)
        else:
            key = (group + '.' + name).removeprefix('pd.options.')
            yield _spec(group, node, name, group, prop=True, desc='查看 pandas 配置项 ' + key)


# ----- Frames, Series, accessors and grouped computations -----

_NUMERIC = set("""abs add all any apply clip combine corr corrwith cov cummax cummin cumprod cumsum
diff div divide dot eq floordiv ge gt idxmax idxmin interpolate kurt kurtosis le lt map mask max mean median
min mod mul multiply ne pct_change pow prod product quantile radd rank rdiv rfloordiv rmod rmul
round rpow rsub rtruediv sem skew std sub subtract sum transform truediv var where agg aggregate""".split())
_COMMON = {
    'add_prefix': "'pre_'", 'add_suffix': "'_new'", 'agg': "['min', 'max', 'mean']",
    'aggregate': "['sum', 'mean']", 'apply': 'lambda v: v * 2', 'asfreq': "'D'",
    'astype': "'string'", 'at_time': "'12:00'", 'between_time': "'09:00', '18:00'",
    'clip': 'lower=0, upper=1000', 'diff': 'periods=1', 'droplevel': '0',
    'dropna': "how='any'", 'drop_duplicates': "keep='first'", 'duplicated': "keep='first'",
    'ewm': 'span=3', 'expanding': 'min_periods=1', 'fillna': '0',
    'head': '5', 'isin': '[0, 1]', 'map': 'lambda v: v * 2', 'nth': '0',
    'nunique': 'dropna=True', 'pipe': 'lambda v: v.head(3)', 'quantile': 'q=0.5',
    'rank': "method='average'", 'rename_axis': "'row'", 'reorder_levels': '[1, 0]',
    'replace': '0, np.nan', 'resample': "'D'", 'rolling': 'window=3', 'round': '2',
    'sample': 'n=min(5, len(df)), random_state=42', 'set_flags': 'allows_duplicate_labels=True',
    'shift': 'periods=1', 'sort_index': 'ascending=False', 'tail': '5', 'take': '[0]',
    'to_excel': "'result.xlsx'", 'to_feather': "'result.feather'", 'to_hdf': "'result.h5', key='data'",
    'to_iceberg': "'namespace.table'", 'to_orc': "'result.orc'", 'to_parquet': "'result.parquet'",
    'to_period': "'D'", 'to_pickle': "'result.pkl'", 'to_sql': "'data', con=...",
    'to_stata': "'result.dta'", 'transform': 'lambda v: v - v.mean()',
    'tz_convert': "'Asia/Shanghai'", 'tz_localize': "'UTC'", 'value_counts': 'dropna=False',
}
_FRAME_ARGS = {
    'assign': 'new_column=df[_NUM_] * 2', 'at': 'df.index[0], _NUM_', 'corrwith': 'x',
    'dot': 'np.ones(x.shape[1])', 'drop': 'columns=[_TXT_]', 'eval': "'new_column = 1 + 2'",
    'explode': '_TXT_', 'filter': 'items=[_TXT_, _NUM_]', 'from_arrow': 'pa.Table.from_pandas(df.head())',
    'from_dict': "df.head().to_dict('list')", 'from_records': "df.head().to_dict('records')",
    'get': '_TXT_', 'groupby': '_TXT_', 'iat': '0, 0', 'iloc': '0',
    'insert': "0, 'new_column', df[_NUM_] * 2", 'isetitem': '0, df[_NUM_]',
    'join': "_MERGE_, rsuffix='_right'", 'loc': 'df.index[0]', 'melt': 'id_vars=[_TXT_]',
    'merge': '_MERGE_, left_index=True, right_index=True', 'nlargest': '5, columns=_NUM_',
    'nsmallest': '5, columns=_NUM_', 'pivot': 'columns=_TXT_, values=_NUM_',
    'pivot_table': "index=_TXT_, values=_NUM_, aggfunc='sum'", 'pop': '_TXT_',
    'query': "'index == index', engine='python'", 'reindex': 'index=df.index[:5]',
    'rename': "columns={_TXT_: 'new_name'}", 'select_dtypes': "include='number'",
    'set_axis': "range(len(df)), axis='index'", 'set_index': '_TXT_',
    'sort_values': 'by=_NUM_, ascending=False', 'xs': 'df.index[0]',
}
_SERIES_ARGS = {
    'at': 's.index[0]', 'asof': 's.index[0]', 'between': '0, 1000',
    'case_when': '[(s < 0, 0)]', 'corr': 's.shift()', 'cov': 's.shift()', 'dot': 's',
    'drop': 'index=s.index[:1]', 'filter': 'items=s.index[:5]', 'from_arrow': 'pa.array(s.head())',
    'get': 's.index[0]', 'groupby': 'df[_TXT_]', 'iat': '0', 'iloc': '0', 'loc': 's.index[0]',
    'nlargest': '5', 'nsmallest': '5', 'pop': 's.index[0]', 'reindex': 's.index[:5]',
    'rename': "'new_name'", 'repeat': '2', 'searchsorted': '0', 'set_axis': 'range(len(s))',
    'sort_values': 'ascending=False', 'xs': 's.index[0]',
}


def _frames(frame):
    group, owner = ('DataFrame', pd.DataFrame) if frame else ('Series', pd.Series)
    for name in _names(owner):
        base, setup = ('df', '') if frame else ('s', _NUM)
        args = (_FRAME_ARGS if frame else _SERIES_ARGS).get(name, _COMMON.get(name))
        suffix, wrap, code = '', '{}', None
        if frame and name in _NUMERIC | {'fillna'}:
            base, setup = 'x', _FRAME
        if name in 'add div divide divmod eq floordiv ge gt le lt mod mul multiply ne pow radd rdiv rdivmod rfloordiv rmod rmul rpow rsub rtruediv sub subtract truediv'.split():
            args = '2'
        if name in ('mask', 'where'):
            args = base + ' > 0, other=0'
        if name in ('align', 'combine_first', 'compare', 'equals', 'reindex_like', 'update'):
            args = base + '.copy()'
        if name == 'combine':
            args = base + '.shift(), np.maximum'
        if name in ('groupby', 'rolling', 'expanding', 'ewm', 'resample'):
            suffix = '.size()' if name == 'groupby' else '.mean()'
            if name != 'groupby' and frame:
                setup, base = _FRAME, 'x'
        if name in ('at_time', 'between_time', 'resample', 'asfreq', 'asof', 'tz_localize', 'tz_convert',
                    'to_timestamp', 'to_period'):
            base, setup = 'x', _TIME
            if frame:
                setup += 'x = x.to_frame()\n'
            if name == 'asof':
                args = 'x.index[0]'
            elif name == 'tz_convert':
                setup += "x = x.tz_localize('UTC')\n"
            elif name == 'to_timestamp':
                setup += "x = x.to_period('h')\n"
        if name in ('droplevel', 'reorder_levels', 'swaplevel') or (not frame and name == 'unstack'):
            setup, base = _MULTI, 'x' if frame else 'x[_NUM_]'
            if name == 'unstack':
                setup += 'x = x.head(100)\n'
        if name in ('iterrows', 'itertuples', 'items'):
            base = base + '.head(10)'
            wrap = 'list({})'
        if name in ('insert', 'isetitem', 'update'):
            code = f'{base}.{name}($ARGS)\nresult = {base}'
        if name in ('plot', 'hist', 'boxplot'):
            base, setup = ('x', _PLOT) if frame else ('s.head(100)', _NUM)
            args = ''
        if name == 'from_arrow':
            setup += 'import pyarrow as pa\n'
        if name == 'pivot':
            base = 'df.head(100).reset_index(drop=True)'
        if name == 'item':
            base = 's.head(1)'
        if name == 'sparse':
            setup, base = (_FRAME, 'x.astype(pd.SparseDtype("float", 0))') if frame else (_NUM, 's.astype(pd.SparseDtype("float", 0))')
            suffix = '.density'
        if name == 'cat':
            setup, base, suffix = _TEXT, 's.astype("category")', '.categories'
        if name == 'dt':
            setup, suffix = _DATE, '.year'
        if name == 'str':
            setup, suffix = _TEXT, '.len()'
        if name in ('list', 'struct'):
            setup = 'import pyarrow as pa\n'
            base, suffix = (_LIST, '.len()') if name == 'list' else (_STRUCT, '.explode()')
        if name == 'style':
            base, suffix = 'df.head(20)', '.highlight_max()'
        yield _spec(group, owner, name, base, args, suffix=suffix, wrap=wrap, code=code,
                    setup=setup, manual=name in _EXTERNAL, index=name in ('at', 'iat', 'loc', 'iloc'))


_STR = dict(center='8', contains="'a', case=False", count="'a'", decode="'utf-8'", encode="'utf-8'",
            endswith="'a'", extract="r'(.+)'", extractall="r'(.)'", find="'a'", findall="r'\\d+'",
            fullmatch="r'.+'", get='0', index="''", join="'-'", ljust='8', match="r'.+'",
            normalize="'NFC'", pad='8', removeprefix="'A'", removesuffix="'A'", repeat='2',
            replace="'a', 'b'", rfind="'a'", rindex="''", rjust='8', slice='0, 2', split="'-'",
            startswith="'a'", translate="str.maketrans('ab', 'AB')", wrap='8', zfill='8')
_DT = dict(as_unit="'ns'", asfreq="'M'", ceil="'D'", floor="'D'", round="'D'",
           strftime="'%Y-%m-%d'", to_period="'M'", tz_convert="'Asia/Shanghai'", tz_localize="'UTC'")


def _catargs(c):
    return dict(add_categories="['__NEW_CATEGORY__']", remove_categories=f'{c}.categories[:1]',
                rename_categories='lambda v: "label_" + str(v)',
                reorder_categories=f'{c}.categories[::-1]', set_categories=f'{c}.categories[:3]')


def _accessors():
    for group, base in [('Series.str', 's.str'), ('Index.str', 'pd.Index(s).str')]:
        for name in _names(pd.Series.str):
            setup = _TEXT
            if name == 'decode':
                setup += "s = s.str.encode('utf-8')\n"
            if name in ('get_dummies', 'extractall', 'cat'):
                setup += 's = s.head(100)\n'
            yield _spec(group, pd.Series.str, name, base, _STR.get(name), setup=setup)
    for name in _names(pd.Series.dt):
        setup = _DATE
        if name in 'components days microseconds nanoseconds seconds to_pytimedelta total_seconds'.split():
            setup += 's = s.diff()\n'
        if name in 'asfreq end_time qyear start_time to_timestamp week weekofyear'.split():
            setup += "s = s.dt.to_period('M')\n"
        if name == 'tz_convert':
            setup += "s = pd.to_datetime(s, utc=True)\n"
        yield _spec('Series.dt', pd.Series.dt, name, 's.dt', _DT.get(name), setup=setup)
    for name in _names(pd.Series.cat):
        yield _spec('Series.cat', pd.Series.cat, name, 's.cat', _catargs('s.cat').get(name),
                    setup=_TEXT + "s = s.astype('category')\n")
    for group, cls, base in [('Series.list', pd.Series.list, _LIST), ('Series.struct', pd.Series.struct, _STRUCT)]:
        for name in _names(cls):
            yield _spec(group, cls, name, 's.' + group.split('.')[1], "'a'" if name == 'field' else None,
                        setup='import pyarrow as pa\ns = ' + base + '\n')
    for frame in (False, True):
        prefix, owner = ('DataFrame', pd.DataFrame) if frame else ('Series', pd.Series)
        for name in _names(owner.sparse):
            setup = _FRAME + 'x = ' + ('x' if frame else 'x.iloc[:, 0]') + '.astype(pd.SparseDtype("float", 0))\n'
            base, args = 'x.sparse', None
            if name == 'to_coo' and not frame:
                setup += 'x.index = pd.MultiIndex.from_arrays([np.arange(len(x)), np.zeros(len(x))])\n'
            if name.startswith('from_'):
                setup = 'from scipy.sparse import coo_matrix\n'
                base, args = 'pd.' + prefix + '.sparse', 'coo_matrix(np.eye(3))'
            yield _spec(prefix + '.sparse', owner.sparse, name, base, args, setup=setup)
        for name in _names(owner.plot):
            setup, base = (_PLOT, 'x.plot') if frame else (_NUM, 's.head(100).plot')
            args = None
            if name in ('hexbin', 'scatter'):
                if not frame:
                    base = 's.head(100).reset_index(drop=True).to_frame("y").reset_index().plot'
                    args = "x='index', y='y'"
                else:
                    setup += "x = x.reset_index(drop=True).reset_index()\n"
                    args = 'x=x.columns[0], y=x.columns[1]'
            if name in ('area', 'pie'):
                base = base.replace('.plot', '.abs().fillna(0).plot')
                if frame and name == 'pie':
                    args = 'y=x.columns[0]'
            yield _spec(prefix + '.plot', owner.plot, name, base, args, setup=setup)


_GROUPS = {
    'DataFrameGroupBy': 'x.groupby(df[_TXT_])',
    'SeriesGroupBy': 'x.iloc[:, 0].groupby(df[_TXT_])',
    'Rolling': 'x.rolling(3)', 'RollingGroupby': 'x.groupby(df[_TXT_]).rolling(3)',
    'Expanding': 'x.expanding()', 'ExpandingGroupby': 'x.groupby(df[_TXT_]).expanding()',
    'ExponentialMovingWindow': 'x.ewm(span=3)',
    'ExponentialMovingWindowGroupby': 'x.groupby(df[_TXT_]).ewm(span=3)',
    'Window': 'x.rolling(3, win_type="triang")',
    'Resampler': 'x.resample("D")',
    'DatetimeIndexResamplerGroupby': 'x.groupby(x.index.day % 2).resample("D")',
    'TimedeltaIndexResamplerGroupby': 'x.groupby(x.index.days % 2).resample("D")',
    'PeriodIndexResamplerGroupby': 'x.groupby(x.index.day % 2).resample("D")',
}


def _groups():
    for group, expr in _GROUPS.items():
        owner = getattr(pd.api.typing, group, None)
        if owner is None:
            continue
        for name in _names(owner):
            setup = _FRAME
            if 'Resampler' in group or name == 'resample':
                setup = _TIME + 'x = x.to_frame()\n'
                if group.startswith('Timedelta'):
                    setup += 'x.index = x.index - x.index[0]\n'
                if group.startswith('Period'):
                    setup += 'x = x.resample("D").sum().to_period("D")\n'
            if name in ('hist', 'boxplot', 'plot'):
                setup += 'x = x.head(10)\n'
            if group == 'PeriodIndexResamplerGroupby' and name == 'size':
                setup += 'g = x.groupby(x.index.day % 2).apply(lambda v: v.resample("D").size())\n'
                yield _spec(group, owner, name, 'g', setup=setup, code='result = g')
                continue
            if group.endswith('ResamplerGroupby') and name in ('indices', 'groups', 'get_group', 'ngroups', 'interpolate'):
                setup += '# 分组重采样对象未实现该接口。取一组后，在该组上执行重采样。\n'
                setup += f'g = next(iter({expr.split(".resample")[0]}))[1].resample("D")\n'
            else:
                setup += f'g = {expr}\n'
            args = dict(agg="'mean'", aggregate="'mean'", apply='lambda y: y.mean()',
                        corrwith='x', filter='lambda y: len(y) > 1', get_group='next(iter(g.indices))',
                        pipe='lambda y: y.mean()', quantile='0.5', take='[0]', transform="'mean'",
                        nth='0', hist='', plot='', boxplot='', rolling='3', ewm='span=3', resample="'D'").get(name)
            if name in ('corr', 'cov') and group.startswith('Series'):
                args = 'x.iloc[:, 0]'
            if name in ('head', 'tail', 'nlargest', 'nsmallest'):
                args = '3'
            suffix = '.mean()' if name in ('rolling', 'expanding', 'ewm', 'resample') else ''
            yield _spec(group, owner, name, 'g', args, setup=setup, suffix=suffix, index=name == 'nth',
                        manual=name == 'online')


# ----- Index objects, typed arrays and scalars -----

_INDEXES = {
    'Index': 'df.index', 'RangeIndex': 'pd.RangeIndex(5)',
    'MultiIndex': "pd.MultiIndex.from_product([['A', 'B'], [1, 2]])",
    'CategoricalIndex': "pd.CategoricalIndex(['A', 'B', 'C'], ordered=True)",
    'DatetimeIndex': _RNG, 'TimedeltaIndex': "pd.timedelta_range('1 day', periods=5)",
    'PeriodIndex': "pd.period_range('2025-01', periods=6, freq='M')",
    'IntervalIndex': _INTERVAL,
}
_ARRAYS = {
    'IntegerArray': "pd.array([1, 2, 3], dtype='Int64')",
    'BooleanArray': "pd.array([False, True], dtype='boolean')",
    'FloatingArray': "pd.array([1, 2, 3], dtype='Float64')",
    'StringArray': "pd.array(['a', 'b'], dtype='string[python]')",
    'ArrowStringArray': "pd.array(['a', 'b'], dtype='string[pyarrow]')",
    'ArrowExtensionArray': "pd.array([1, 2, 3], dtype='int64[pyarrow]')",
    'NumpyExtensionArray': 'pd.arrays.NumpyExtensionArray(np.array([1, 2, 3]))',
    'Categorical': "pd.Categorical(['A', 'B', 'C'], ordered=True)",
    'DatetimeArray': _RNG + '.array', 'TimedeltaArray': _INDEXES['TimedeltaIndex'] + '.array',
    'PeriodArray': _INDEXES['PeriodIndex'] + '.array', 'IntervalArray': _INTERVAL + '.array',
    'SparseArray': 'pd.arrays.SparseArray([0, 0, 1])',
    'ExtensionArray': 'df[_NUM_].array',
}
_INDEX_ARGS = {
    'asof': 'x[0]', 'asof_locs': 'x[:2], np.ones(len(x), dtype=bool)', 'astype': "'string'",
    'check_for_ordered': "'min'", 'contains': '1', 'delete': '0', 'drop': 'x[:1]', 'droplevel': '0',
    'fillna': 'x[0]', 'from_arrays': "[['A', 'B'], [1, 2]]",
    'from_breaks': '[0, 1, 3]', 'from_frame': 'df.head()', 'from_product': "[['A', 'B'], [1, 2]]",
    'from_range': 'range(5)', 'from_tuples': "[(0, 1), (1, 2)]",
    'from_fields': "year=[2025, 2026], month=[1, 2], freq='M'", 'from_ordinals': "[0, 1], freq='M'",
    'from_codes': "[0, 1], categories=['A', 'B']", 'get_indexer': 'x[:2]',
    'get_indexer_for': 'x[:2]', 'get_indexer_non_unique': 'x[:2]', 'get_level_values': '0',
    'get_loc': 'x[0]', 'get_loc_level': 'x[0]', 'get_locs': '[slice(None), 1]',
    'get_slice_bound': "x[0], 'left'", 'groupby': 'np.arange(len(x)) % 2',
    'indexer_at_time': "'00:00'", 'indexer_between_time': "'00:00', '12:00'", 'insert': '0, x[0]',
    'isin': 'x[:2]', 'map': 'str', 'overlaps': 'pd.Interval(0, 1)', 'putmask': 'x == x[0], x[0]',
    'reindex': 'x[:2]', 'rename': "'Label'", 'reorder_levels': '[1, 0]', 'repeat': '2',
    'reshape': 'len(x), 1', 'searchsorted': 'x[0]', 'set_closed': "'left'", 'snap': "'s'",
    'set_codes': 'x.codes', 'set_levels': 'x.levels', 'set_names': "['Label']",
    'set_ordered': 'True', 'shift': '1', 'swapaxes': '0, 0', 'take': '[0]', 'where': 'x != x[0]',
    **_DT, **_catargs('x'),
}
for _op in 'append difference equals identical intersection is_ join symmetric_difference union equal_levels'.split():
    _INDEX_ARGS[_op] = 'x[:2]'


def _index(group, owner, expression):
    for name in _names(owner):
        setup = 'x = ' + expression + '\n'
        base = 'x'
        args = _INDEX_ARGS.get(name)
        manual = False
        suffix = ''
        if name == 'round' and 'time' not in group.lower():
            args = '0'
        if name == 'str':
            setup += 'x = pd.Index(x.map(str))\n'
            suffix = '.len()'
        if name == 'item':
            base = 'x[:1]'
        if name == 'tz_convert':
            setup += 'x = x.tz_localize("UTC")\n'
        if name == 'from_spmatrix':
            setup = 'from scipy.sparse import csr_matrix\n'
            base, args = 'pd.arrays.SparseArray', 'csr_matrix([[0], [1]])'
        if name == 'droplevel' and group != 'MultiIndex':
            setup += 'x = pd.MultiIndex.from_arrays([x, np.arange(len(x))])\n'
        if name == 'shift' and group.endswith('Index') and group not in ('PeriodIndex', 'DatetimeIndex', 'TimedeltaIndex'):
            setup += '# 普通索引需先转为 Series 再平移。\nx = x.to_series()\n'
        if name == 'shift' and group in ('ExtensionArray', 'arrays.NumpyExtensionArray'):
            args = '1, fill_value=x[0]'
        if name == 'interpolate':
            args = ("method='linear', axis=0, index=pd.RangeIndex(len(x)), limit=None, "
                    "limit_direction='forward', limit_area=None, copy=True")
        if group == 'MultiIndex':
            if name in ('set_names', 'rename'):
                args = "['Level_1', 'Level_2']"
            if name == 'astype':
                args = "'object'"
            if name == 'searchsorted':
                args = 'x[0:1]'
        if 'Interval' in group and name == 'from_arrays':
            args = '[0, 1], [1, 3]'
        yield _spec(group, owner, name, base, args, setup=setup, suffix=suffix, manual=manual)


def _scalars():
    values = {'Timestamp': "pd.Timestamp('2025-03-08 12:34')", 'Period': "pd.Period('2025-03', freq='M')",
              'Timedelta': "pd.Timedelta('2 days 3 hours')", 'Interval': 'pd.Interval(0, 4)',
              'NaTType': 'pd.NaT'}
    args = {**_DT, 'astimezone': "'Asia/Shanghai'", 'combine': 'x.date(), x.time()',
            'fromisocalendar': '2025, 1, 3', 'fromisoformat': "'2025-03-08'", 'fromordinal': '739318',
            'fromtimestamp': '0', 'overlaps': 'pd.Interval(2, 5)', 'replace': 'year=2026',
            'strptime': "'2025-03-08', '%Y-%m-%d'", 'utcfromtimestamp': '0', 'view': "'int64'"}
    for group, expr in values.items():
        owner = getattr(pd, group, pd.api.typing.NaTType)
        for name in _names(owner):
            setup = 'x = ' + expr + '\n'
            if name in ('tz_convert', 'astimezone'):
                setup += "x = x.tz_localize('UTC')\n"
            value = "'D'" if group == 'Period' and name == 'now' else args.get(name)
            yield _spec(group, owner, name, 'x', value, setup=setup, manual=name == 'strptime')


def _style():
    from pandas.io.formats.style import Styler
    args = {
        'apply': "lambda s: ['color: blue'] * len(s)", 'apply_index': "lambda s: ['color: blue'] * len(s)",
        'concat': 'x.head(1).style', 'format': 'precision=2', 'hide': "axis='index'",
        'map': "lambda v: 'color: blue'", 'map_index': "lambda v: 'color: blue'",
        'pipe': 'lambda s: s.highlight_max()', 'relabel_index': '[str(i) for i in range(len(x))]',
        'set_caption': "'Summary'", 'set_properties': "color='blue'",
        'set_table_attributes': """'class="data"'""", 'set_td_classes': 'x.astype(str)',
        'set_tooltips': 'x.astype(str)', 'set_uuid': "'example'", 'to_excel': "'result.xlsx'",
        'use': 'x.style.highlight_max().export()', 'from_custom_template': "'templates'",
    }
    for name in _names(Styler):
        yield _spec('DataFrame.style', Styler, name, 'x.style', args.get(name),
                    setup=_FRAME + 'x = x.head(12)\n', manual=name in _EXTERNAL)


def _types():
    for group in [n for n in pd.__all__ if n.endswith('Dtype')] + ['ExtensionDtype']:
        cls = getattr(pd, group, pd.api.extensions.ExtensionDtype)
        setup = 'x = pd.' + group + '(' + _ROOT.get(group, '') + ')\n'
        if group == 'ArrowDtype':
            setup = 'import pyarrow as pa\n' + setup
        if group == 'ExtensionDtype':
            setup = 'x = pd.Int64Dtype()\n'
        for name in _names(cls):
            # empty() allocates uninitialised storage. Never inspect its contents.
            args = {'is_dtype': 'df[_NUM_].dtype', 'empty': '(0,)', 'construct_from_string': 'str(x)',
                    'from_numpy_dtype': 'x.numpy_dtype',
                    'update_dtype': 'x', 'validate_categories': "['A', 'B']", 'validate_ordered': 'True'}.get(name)
            yield _spec(group, cls, name, 'x', args, setup=setup, manual=name == 'reset_cache', prop=name=='type',
                        suffix='.shape' if name == 'empty' else '')


def _offsets():
    for name in sorted(pd.offsets.__all__):
        owner = getattr(pd.offsets, name)
        group = 'DateOffset' if name == 'DateOffset' and owner is pd.DateOffset else 'offsets.' + name
        for method in _names(owner):
            dt_arg = method.startswith('is_') or method in ('rollforward', 'rollback', 'get_year_end', 'get_weeks', 'year_has_extra_week')
            args = "pd.Timestamp('2025-01-01')" if dt_arg else None
            yield _spec(group, owner, method, 'x', args, setup=f'x = pd.offsets.{name}()\n')


def _misc():
    examples = [
        ('Flags', pd.Flags, 'df.flags', ''),
        ('NamedAgg', pd.NamedAgg, 'pd.NamedAgg(_NUM_, "sum")', ''),
        ('Expression', pd.api.typing.Expression, 'pd.col(_NUM_)', ''),
        ('FrozenList', pd.api.typing.FrozenList, 'pd.api.typing.FrozenList([1, 2, 3])', ''),
        ('pd.api.interchange.DataFrame', pd.api.interchange.DataFrame, 'df.__dataframe__()', ''),
        ('pd.api.indexers.FixedForwardWindowIndexer', pd.api.indexers.FixedForwardWindowIndexer,
         'pd.api.indexers.FixedForwardWindowIndexer(window_size=3)', ''),
        ('pd.api.indexers.VariableOffsetWindowIndexer', pd.api.indexers.VariableOffsetWindowIndexer,
         f'pd.api.indexers.VariableOffsetWindowIndexer(index={_RNG}, offset=pd.offsets.BDay())', ''),
        ('pd.api.indexers.BaseIndexer', pd.api.indexers.BaseIndexer, 'pd.api.indexers.BaseIndexer()', ''),
        ('ExcelFile', pd.ExcelFile, "pd.ExcelFile('input.xlsx')", ''),
        ('ExcelWriter', pd.ExcelWriter, "pd.ExcelWriter('result.xlsx')", ''),
        ('HDFStore', pd.HDFStore, "pd.HDFStore('input.h5')", ''),
        ('JsonReader', pd.api.typing.JsonReader, "pd.read_json('input.jsonl', lines=True, chunksize=100)", ''),
        ('TextFileReader', pd.io.parsers.TextFileReader, "pd.read_csv('input.csv', chunksize=100)", ''),
        ('StataReader', pd.api.typing.StataReader, "pd.read_stata('input.dta', iterator=True)", ''),
        ('SASReader', pd.api.typing.SASReader, "pd.read_sas('input.sas7bdat', iterator=True)", ''),
    ]
    for group, owner, expr, setup in examples:
        for name in _names(owner):
            manual = group in ('ExcelFile', 'ExcelWriter', 'HDFStore', 'JsonReader', 'StataReader', 'SASReader', 'TextFileReader')
            args = {'get_window_bounds': 'num_values=5', 'get_column': '0', 'get_column_by_name': '_TXT_',
                    'select_columns': '[0]', 'select_columns_by_name': '[_TXT_]', 'index': '1',
                    'difference': '[2]', 'union': '[4]', 'case_when': '[(pd.col(_NUM_) < 0, 0)]',
                    'check_extension': "'xlsx'"}.get(name)
            yield _spec(group, owner, name, 'x', args, setup=setup + 'x = ' + expr + '\n', manual=manual)


@lru_cache(maxsize=1)
def _templates():
    from itertools import chain
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        generators = [_frames(True), _frames(False), _modules(), _accessors(), _groups(), _style()]
        generators.extend(_index(group, getattr(pd, group), expr) for group, expr in _INDEXES.items())
        generators.extend(_index('arrays.' + group if group not in ('Categorical', 'ExtensionArray') else group,
                                 getattr(pd.arrays, group, pd.api.extensions.ExtensionArray), expr)
                          for group, expr in _ARRAYS.items())
        generators.extend([_scalars(), _types(), _offsets(), _misc(), _options(pd.options)])
        return list({op['api']: op for op in chain.from_iterable(generators)}.values())


_TOKEN = re.compile(r'_(?:NUM|TXT|ALT|DATE|MERGE|LEFT|RIGHT)_')


def _literal(df, pos):
    if pos is None:
        return 'df.columns[0]'
    name = df.columns[pos]
    if type(name) is str and '{{' not in name and '}}' not in name and len(name) <= 100:
        return repr(name)
    return f'df.columns[{pos}]'


def library(df, df2=None):
    """Return an independent, JSON-serializable list bound to the active columns."""
    types = pd.api.types
    nums, text, dates = [], [], []
    for i, dtype in enumerate(df.dtypes):
        if types.is_numeric_dtype(dtype) and not (types.is_bool_dtype(dtype) or types.is_complex_dtype(dtype)):
            nums.append(i)
        elif types.is_datetime64_any_dtype(dtype):
            dates.append(i)
        else:
            text.append(i)
    nums0 = nums[0] if nums else 0 if len(df.columns) else None
    txt = text[0] if text else 0 if len(df.columns) else None
    alt = text[1] if len(text) > 1 else nums0
    date = dates[0] if dates else txt
    repl = dict(_NUM_=_literal(df, nums0), _TXT_=_literal(df, txt), _ALT_=_literal(df, alt),
                _DATE_=_literal(df, date), _MERGE_='df2' if df2 is not None else 'df.head(5)',
                _LEFT_='df', _RIGHT_='df2' if df2 is not None else 'df.head(5)')

    def bind(value):
        return _TOKEN.sub(lambda m: repl[m[0]], value)

    # Expose the input Series separately from the arguments of its methods.
    # For very wide tables keep an editable expression instead of duplicating
    # a long list of column options across hundreds of entries.
    selectors = {}
    if len(df.columns) <= 24:
        selectors['options'] = [dict(label=str(name), value=_literal(df, i)) for i, name in enumerate(df.columns)]
    ops = []
    for op in _templates():
        code = op['code']
        if not text:
            code = code.replace('groupby(df[_TXT_])', "groupby(df[_TXT_].rename('group_key'))")
        if not nums:
            fallback = "pd.Series(np.arange(len(df)), index=df.index, name='行号')"
            preface = "# 没有数值列，以行号演示。\n"
            code = code.replace(_FRAME, preface + "x = " + fallback + ".to_frame()\n")
            code = code.replace(_NUM, preface + "s = " + fallback + "\n")
            code = code.replace("x = df[_NUM_].copy()", preface + "x = " + fallback)
            if op['api'] in ('DataFrame.nlargest', 'DataFrame.nsmallest'):
                code = preface + "df = df.assign(行号=np.arange(len(df)))\n" + code
            if op['api'] in ('pd.cut', 'pd.qcut', 'pd.to_timedelta', 'ExtensionArray.interpolate'):
                code = preface + "s = " + fallback + "\n" + code.replace('df[_NUM_].array', 's.array')
        if not dates and not text and _DATE in code:
            code = code.replace(_DATE, "s = pd.Series(pd.date_range('2025-01-01', periods=len(df), freq='h'))\n")
        params = [dict(p, value=bind(p['value'])) for p in op['params']]
        if not nums and op['api'] in ('DataFrame.nlargest', 'DataFrame.nsmallest'):
            params[1]['value'] = "'行号'"
        if not nums and op['api'] in ('pd.cut', 'pd.qcut', 'pd.to_timedelta'):
            params[0]['value'] = 's'
        if len(df.columns):
            for token in ('_NUM_', '_DATE_', '_TXT_'):
                if 'df[' + token + ']' in code and code.startswith('s = '):
                    code = code.replace('df[' + token + ']', 'df[{{sourceColumn}}]')
                    params.insert(0, dict(key='sourceColumn', label='数据列', value=repl[token], **selectors))
                    break
        ops.append(dict(op, params=params, code=bind(code)))
    return ops
