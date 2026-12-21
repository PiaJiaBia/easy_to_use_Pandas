"""Check the searchable catalog against pandas itself, then exercise real previews."""

import ast
import json
from pathlib import Path
import re
import sys

import pandas as pd
import pytest
from pandas.io.formats.style import Styler

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
from engine import Engine
from library import library


@pytest.fixture(scope='module')
def items():
    return library(Engine().df)


def _render(item, **overrides):
    params = {p['key']: p['value'] for p in item['params']}
    assert len(params) == len(item['params'])
    assert params.keys() == set(re.findall(r'\{\{(\w+)\}\}', item['code'])), item['api']
    for p in item['params']:
        if 'options' in p:
            assert p['value'] in {opt['value'] for opt in p['options']}
    assert overrides.keys() <= params.keys()
    params.update(overrides)
    return re.sub(r'\{\{(\w+)\}\}', lambda m: params[m[1]], item['code'])


def test_directory_covers_installed_pandas(items):
    present = {x['api'] for x in items}
    assert len(present) == len(items) == len({x['id'] for x in items})
    json.dumps(items, allow_nan=False)
    # Public namespace exports. api.types also exposes documented predicates
    # that are intentionally absent from its wildcard imports.
    modules = [pd, pd.arrays, pd.api, pd.errors, pd.offsets, pd.plotting, pd.testing,
               pd.io.api, pd.io.json, pd.io.excel, pd.io.parsers, pd.io.sas,
               pd.tseries.api, pd.tseries.frequencies, pd.tseries.holiday]
    modules += [getattr(pd.api, name) for name in pd.api.__all__]
    for module in modules:
        group = 'pd.offsets' if module is pd.offsets else module.__name__.replace('pandas', 'pd', 1)
        assert {group + '.' + name for name in module.__all__} <= present
    owners = {'DataFrame.style': Styler, 'pd.api.types': pd.api.types, 'pd.util': pd.util,
              'pd.api.interchange.DataFrame': pd.api.interchange.DataFrame,
              'ExtensionArray': pd.api.extensions.ExtensionArray,
              'ExtensionDtype': pd.api.extensions.ExtensionDtype, 'Index.str': pd.Index.str}
    for name in pd.__all__:
        cls = getattr(pd, name)
        if isinstance(cls, type):
            owners[name] = cls
    for name in pd.arrays.__all__:
        owners['Categorical' if name == 'Categorical' else 'arrays.' + name] = getattr(pd.arrays, name)
    for cls in [pd.DataFrame, pd.Series]:
        for key in cls._accessors:
            owners[cls.__name__ + '.' + key] = getattr(cls, key)
    for name in pd.api.typing.__all__:
        cls = getattr(pd.api.typing, name)
        if isinstance(cls, type):
            owners[name] = cls
    for name in pd.offsets.__all__:
        owners['DateOffset' if name == 'DateOffset' else 'offsets.' + name] = getattr(pd.offsets, name)
    for group, owner in owners.items():
        expected = {group + '.' + name for name in dir(owner)
                    if not name.startswith('_') and not (owner is pd.util and name == 'version')}
        assert not expected - present, sorted(expected - present)


def test_side_effects_require_manual_run(items):
    writes = set('to_clipboard to_excel to_feather to_hdf to_iceberg to_orc to_parquet '
                 'to_pickle to_sql to_stata ExcelFile ExcelWriter HDFStore set_option reset_option '
                 'set_eng_float_format show_versions test reset_cache from_custom_template'.split())
    files = {'ExcelFile', 'ExcelWriter', 'HDFStore', 'JsonReader', 'SASReader',
             'StataReader', 'TextFileReader'}
    for item in items:
        if not item['group'].startswith('pd.options.') and (item['name'] in writes or item['group'] in files or
                item['name'].startswith(('read_', 'register', 'deregister'))):
            assert item['manual'], item['api']
        code = _render(item)
        tree = ast.parse(code, filename=item['api'])
        if not item['manual']:
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in writes, item['api']
                    assert not node.func.attr.startswith(('read_', 'register', 'deregister')), item['api']
                if isinstance(node, ast.Constant):
                    assert node.value is not Ellipsis, item['api']


def test_column_names_are_data():
    name = "x']; raise AssertionError('injected'); #"
    df = pd.DataFrame({name: [4, 6], "{{arg1}}": ['a', 'b'], '_TXT_': [1, 2]})
    ops = {op['api']: op for op in library(df)}
    for item in ops.values():
        compile(_render(item), item['api'], 'exec')
    env = {'df': df}
    exec(_render(ops['Series.sum']), env)
    assert env['result'] == 10
    exec(_render(ops['Series.sum'], sourceColumn="'_TXT_'"), env)
    assert env['result'] == 3
    exec(_render(ops['Series.str.upper']), env)
    assert env['result'].tolist() == ['A', 'B']


def test_run_every_automatic_example(items):
    """Exercise the real execution, table conversion, chart and JSON response path."""
    engine = Engine()
    errors = []
    baseline = engine.df.copy(deep=True)
    for item in items:
        if item['manual']:
            continue
        try:
            preview = engine.run(_render(item))
            assert 'rows' in preview and 'chartRows' in preview
            json.dumps(preview, allow_nan=False)
        except Exception as exc:
            errors.append(f"{item['api']}: {type(exc).__name__}: {exc}")
    pd.testing.assert_frame_equal(engine.df, baseline)
    assert not errors, '\n'.join(errors)
