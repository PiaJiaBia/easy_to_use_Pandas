'use strict';
const $ = (s) => document.querySelector(s),
  $$ = (s) => Array.from(document.querySelectorAll(s));
const esc = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const fmt = (n) =>
  Number.isFinite(n) ? n.toLocaleString('en-US', { maximumFractionDigits: 4 }) : String(n ?? '');
function ico(name) {
  const key = name
    .split('-')
    .map((x) => x.charAt(0).toUpperCase() + x.slice(1))
    .join('');
  return lucide.createElement(lucide.icons[key] || lucide.icons.Box).outerHTML;
}
lucide.createIcons();
const auth = location.hash.slice(1) || sessionStorage.getItem('session');
if (auth) {
  sessionStorage.setItem('session', auth);
  history.replaceState(null, '', '/');
}
async function api(op, data = {}) {
  const form = data instanceof FormData;
  const res = await fetch('/api/' + op, {
    method: 'POST',
    headers: { 'X-PandaLab': auth, ...(form ? {} : { 'Content-Type': 'application/json' }) },
    body: form ? data : JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: '本地内核连接失败，请重新启动应用。' }));
    throw Object.assign(new Error(err.error), err);
  }
  return op === 'export' ? res.blob() : res.json();
}
function setOptions(select, options, value) {
  select.replaceChildren(...options.map(([id, name]) => new Option(name, id)));
  select.value = String(value);
  if (select.selectedIndex < 0) select.selectedIndex = 0;
}
let toastTimer;
function toast(text) {
  $('#toast').textContent = text;
  $('#toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($('#toast').hidden = true), 3600);
}
function modal(title, content) {
  $('#dialoghead h2').textContent = title;
  $('#content').innerHTML = content;
  if (!$('#dialog').open) $('#dialog').showModal();
}
function closeDialog() {
  $('#dialog').close();
}
$('#close').onclick = closeDialog;
$('#dialog').onclick = (e) => {
  if (e.target === $('#dialog')) closeDialog();
};
function confirmAction(title, message, label, callback) {
  modal(
    title,
    '<p>' +
      esc(message) +
      '</p><br><div class="row"><div class="space"></div><button class="border" id="cancel">取消</button><button class="primary" id="confirm">' +
      esc(label) +
      '</button></div>',
  );
  $('#confirm').onclick = () => {
    closeDialog();
    callback();
  };
  $('#cancel').onclick = closeDialog;
}
function closeMenus() {
  $$('.menu').forEach((m) => (m.hidden = true));
}
function menu(id, items) {
  const m = $('#' + id),
    show = m.hidden;
  closeMenus();
  if (!show) return;
  m.replaceChildren();
  for (const item of items) {
    if (!item) {
      m.append(document.createElement('hr'));
      continue;
    }
    if (typeof item === 'string') {
      const mini = document.createElement('div');
      mini.className = 'mini';
      mini.textContent = item;
      m.append(mini);
      continue;
    }
    const [label, icon, action, current] = item,
      btn = document.createElement('button');
    if (current) btn.className = 'current';
    btn.innerHTML = ico(icon) + esc(label);
    btn.disabled = !action;
    btn.onclick = () => {
      closeMenus();
      action?.();
    };
    m.append(btn);
  }
  m.hidden = false;
  if (m.getBoundingClientRect().bottom > innerHeight - 8)
    m.style.maxHeight = innerHeight - m.getBoundingClientRect().top - 12 + 'px';
}
document.addEventListener('click', (e) => {
  if (!e.target.closest('.popover')) closeMenus();
});
function save(data, name) {
  const a = document.createElement('a'),
    url = data instanceof Blob ? URL.createObjectURL(data) : data;
  a.href = url;
  a.download = name;
  a.click();
  if (data instanceof Blob) setTimeout(() => URL.revokeObjectURL(url), 10000);
}

const icons = {
  数据查看: 'table-2',
  筛选排序: 'list-filter',
  数据清洗: 'brush-cleaning',
  列与索引: 'columns-3',
  数值计算: 'calculator',
  统计分析: 'chart-column',
  分组聚合: 'layers',
  合并拼接: 'git-merge',
  透视重塑: 'pivot-table',
  时间序列: 'calendar-days',
  文本处理: 'case-sensitive',
  窗口计算: 'panels-top-left',
};
const custom = {
  id: 'custom',
  name: '自定义代码',
  group: '',
  api: 'Python',
  code: 'result = df',
  params: [],
  desc: '直接编辑 Python 代码，最后一行的表达式或 result 作为输出。',
  chart: 'table',
};
const source = {
  ...custom,
  id: 'source',
  name: '查看当前数据',
  api: 'DataFrame',
  desc: '当前工作数据 df。点击左侧操作，预览处理后的结果。',
};
let ds,
  library = [],
  active,
  groupOpen = '分组聚合',
  libraryGroup = '',
  all = false,
  loadingLib = false,
  libraryError = '';
let lastResult,
  view = 'chart',
  revision = 0,
  busy = false,
  pending = false,
  timer,
  changing = false,
  valid = false,
  editing = false;
let records = [],
  errorLine = null,
  latestCode = '',
  waitingChoice = false;
const chart = new Preview();
const fileManager = setupFiles();
const editor = CodeMirror.fromTextArea($('#code'), {
  mode: 'python',
  lineNumbers: true,
  indentUnit: 4,
  tabSize: 4,
  matchBrackets: true,
  autoCloseBrackets: true,
  lineWrapping: false,
  placeholder: '输入 Python 代码，例如 result = df.describe()',
  extraKeys: {
    'Ctrl-Enter': () => execute(),
    'Cmd-Enter': () => execute(),
    'Ctrl-Space': () => autocomplete(),
    Tab: (cm) => (cm.somethingSelected() ? cm.indentSelection('add') : cm.replaceSelection('    ')),
    'Shift-Tab': (cm) => cm.indentSelection('subtract'),
  },
});
function autocomplete() {
  const pos = editor.getCursor(),
    before = editor.getLine(pos.line).slice(0, pos.ch);
  const word = before.match(/[\w\u0080-\uffff]*$/)[0],
    base = before.slice(0, before.length - word.length);
  const context = base.endsWith('pd.') ? 'pd' : base.endsWith('.') ? 'DataFrame' : '';
  const items = context
    ? library.filter((a) => a.group === context).map((a) => a.name)
    : ['df', 'df2', 'pd', 'np', 'result', 'plt', ...ds.fields];
  const list = items.filter((x) => x.startsWith(word) && x !== word).slice(0, 400);
  if (list.length)
    editor.showHint({
      completeSingle: false,
      hint: () => ({ list, from: { ...pos, ch: pos.ch - word.length }, to: pos }),
    });
}
function refreshLibrary() {
  const saved = ds;
  library = [];
  loadingLib = true;
  libraryError = '';
  api('library')
    .then((items) => {
      if (saved !== ds) return;
      library = items;
    })
    .catch((e) => {
      if (saved === ds) libraryError = e.message;
    })
    .finally(() => {
      if (saved !== ds) return;
      loadingLib = false;
      if (all || $('#search').value) renderList();
      else updateCount();
    });
}
function updateCount() {
  $('#count').textContent = all
    ? library.length
      ? fmt(library.length) + ' 项'
      : ''
    : ds.recipes.length + ' 项操作';
}
const families = {
  数据读写:
    /^(?:pd\.io\.|.*\.(read_|to_(?:clipboard|csv|json|xml|orc|feather|excel|html|stata|latex|hdf|pickle|parquet|sql|xarray|iceberg|markdown))|(?:pd\.)?(?:Excel|HDFStore|.*Reader))/,
  清洗与筛选:
    /\.(?:at|iat|loc|iloc|drop.*|filter|select_dtypes|query|head|tail|sample|where|mask|clip|duplicated|replace|isna|isnull|notna|notnull|fillna|ffill|bfill|interpolate|sort.*|nlargest|nsmallest)$/,
  分组与窗口:
    /(?:Group[Bb]y|Rolling|Expanding|ExponentialMovingWindow|Resampler|^Window\.|\.(?:groupby|rolling|expanding|ewm|resample|agg|aggregate|transform|Grouper)$)/,
  计算与统计:
    /\.(?:add|sub|mul|pow|.*div|abs|mod|round|sum|prod|mean|median|mode|min|max|count|value_counts|nunique|size|rank|std|var|skew|kurt.*|sem|describe|quantile|corr.*|cov|cum.*|diff|pct_change|idxmin|idxmax|shift|apply|map|eval)$/,
  合并与重塑:
    /\.(?:merge.*|concat|join|combine.*|melt|stack|unstack|pivot.*|crosstab|wide_to_long|lreshape|explode|transpose|T|get_dummies|from_dummies|cut|qcut|factorize)$/,
  索引与列:
    /Index\.|\.indexers\.|\.(?:index|.*index.*|columns|insert|assign|rename.*|add_prefix|add_suffix|pop|keys)$/,
  文本处理: /\.str\./,
  时间与日期:
    /(?:^offsets\.|^pd\.(?:offsets|tseries)|^Series\.dt\.|Period|Timedelta|Timestamp|Datetime|DateOffset|Holiday|Resampler|_date|date_range|interval_range|timedelta_range|period_range)/,
  绘图与样式: /(?:\.(?:plot|plotting|style)(?:\.|$)|\.(?:boxplot|hist)$)/,
  类型与数组:
    /(?:Dtype|\.types\.|Array|Categorical|\.cat\.|\.list\.|\.struct\.|\.sparse\.|\.arrays\.|\.astype$)/,
  设置与扩展: /^pd\.(?:options|api|testing|errors|util)|_option$/,
};
setOptions(
  $('#family'),
  [
    ['', '全部功能分类'],
    ...Object.keys(families).map((k) => [k, k]),
    ['auto', '仅一键运行'],
    ['manual', '仅手动运行'],
  ],
  '',
);
$('#family').onchange = () => {
  libraryGroup = '';
  renderList(true);
};
function renderList(scroll = false) {
  const list = $('#list'),
    q = $('#search')
      .value.trim()
      .toLowerCase()
      .replace(/^pandas\./, 'pd.')
      .replace(/^df\./, 'dataframe.')
      .replace(/\(\)$/, ''),
    isApi = all;
  $('.families').hidden = !all;
  const category = all ? $('#family').value : '';
  $('#common').classList.toggle('active', !all);
  $('#all').classList.toggle('active', all);
  updateCount();
  const arr = all ? library : ds.recipes;
  const groups = new Map();
  let matches = 0;
  for (const a of arr) {
    if ((category === 'manual' && !a.manual) || (category === 'auto' && a.manual)) continue;
    if (families[category] && !families[category].test(a.api)) continue;
    if (q && !(a.name + ' ' + a.api + ' ' + a.group).toLowerCase().includes(q)) continue;
    if (!groups.has(a.group)) groups.set(a.group, []);
    groups.get(a.group).push(a);
    matches++;
  }
  const frag = document.createDocumentFragment();
  const action = (a, host) => {
    const btn = document.createElement('button');
    btn.className = 'item' + (isApi ? ' api' : '') + (a.id === active?.id ? ' selected' : '');
    btn.dataset.id = a.id;
    btn.innerHTML =
      (a === custom ? ico('square-pen') : '') +
      '<span>' +
      esc(a.name) +
      '</span>' +
      (isApi ? (a.manual ? ico('pencil-line') : '') : '<code>' + esc(a.api) + '</code>');
    btn.title = a.api + (a.signature || '') + '\n' + a.desc + (a.manual ? '\n确认参数后手动运行' : '');
    btn.onclick = () => choose(a);
    host.append(btn);
  };
  if (!all && (!q || '自定义代码 python'.includes(q))) action(custom, frag);
  if (all && (q || category)) $('#count').textContent = fmt(matches) + ' 项';
  for (const [group, ops] of groups) {
    const opened = (q && matches <= 180) || (all ? libraryGroup : groupOpen) === group;
    const b = document.createElement('button');
    b.className = 'group' + (opened ? ' open' : '');
    b.innerHTML =
      ico(icons[group] || 'braces') +
      '<span>' +
      esc(group) +
      '</span>' +
      (all ? '<small>' + ops.length + '</small>' : '') +
      ico(opened ? 'chevron-down' : 'chevron-right');
    b.title = group;
    b.setAttribute('aria-expanded', String(opened));
    b.onclick = () => {
      if (q && matches <= 180) {
        const wrap = b.nextElementSibling;
        wrap.hidden = !wrap.hidden;
        b.classList.toggle('open', !wrap.hidden);
        b.setAttribute('aria-expanded', String(!wrap.hidden));
        b.lastElementChild.outerHTML = ico(wrap.hidden ? 'chevron-right' : 'chevron-down');
        return;
      }
      if (all) libraryGroup = opened ? '' : group;
      else groupOpen = opened ? '' : group;
      renderList();
      const item = $$('#list .group').find((x) => x.title === group);
      if (item && item.getBoundingClientRect().top < list.getBoundingClientRect().top)
        item.scrollIntoView({ block: 'start' });
      if (!opened) item?.nextElementSibling?.firstChild?.scrollIntoView({ block: 'nearest' });
    };
    frag.append(b);
    if (opened) {
      const wrap = document.createElement('div');
      for (const a of ops) action(a, wrap);
      frag.append(wrap);
    }
  }
  if (!matches && !frag.childElementCount) {
    const tip = document.createElement('p');
    tip.className = 'menuhint';
    tip.textContent =
      all && loadingLib ? '正在读取 API…' : all && libraryError ? libraryError : '没有匹配的操作';
    frag.append(tip);
  }
  if (q && !all) {
    const more = document.createElement('button');
    more.className = 'group accent';
    more.innerHTML = ico('search') + '在全部 API 中查找';
    more.onclick = () => selectCatalog(true);
    frag.append(more);
  }
  list.replaceChildren(frag);
  if (scroll) list.scrollTop = 0;
}
function selectCatalog(showAll) {
  all = showAll;
  if (showAll && !library.length && !loadingLib) refreshLibrary();
  renderList(true);
}
$('#common').onclick = () => selectCatalog(false);
$('#all').onclick = () => selectCatalog(true);
$('#search').oninput = () => renderList(true);
$('#search').onkeydown = (e) => {
  if (e.key === 'Enter') {
    const q = e.target.value.trim().toLowerCase(),
      arr = all ? library : ds.recipes;
    const a = arr.find((x) => [x.name, x.api].some((name) => name.toLowerCase() === q));
    if (a) choose(a);
    else if (!all && !$('#list .item:not([data-id=custom])')) selectCatalog(true);
    else $('#list .item:not([data-id=custom])')?.click();
  }
};
const paramHolders = new Map();
function generate(a) {
  const map = new Map(a.params.map((x) => [x.key, x.value])),
    spans = [];
  let offset = 0;
  const text = a.code.replace(/\{\{(\w+)\}\}/g, (match, key, index) => {
    if (!map.has(key)) return match;
    const value = String(map.get(key)),
      start = offset + index;
    spans.push([key, start, start + value.length]);
    offset += value.length - match.length;
    return value;
  });
  editing = true;
  editor.setValue(text);
  editor.clearHistory();
  paramHolders.clear();
  for (const [key, from, to] of spans) {
    if (!paramHolders.has(key)) paramHolders.set(key, []);
    paramHolders.get(key).push(
      editor.markText(editor.posFromIndex(from), editor.posFromIndex(to), {
        inclusiveLeft: true,
        inclusiveRight: true,
        clearWhenEmpty: false,
      }),
    );
  }
  editing = false;
  editor.scrollTo(0, 0);
  drawParams();
}
function drawParams() {
  const box = $('#params');
  box.replaceChildren();
  if (active.manual) {
    const warn = document.createElement('span');
    warn.className = 'warn';
    warn.textContent = '检查参数后手动运行';
    box.append(warn);
  }
  active.params.forEach((p) => {
    const label = document.createElement('label');
    label.append(document.createTextNode(p.label));
    const input = document.createElement(p.options ? 'select' : 'input');
    if (p.options) {
      setOptions(
        input,
        p.options.map((x) => [x.value, x.label]),
        p.value,
      );
    } else {
      input.className = 'field';
      input.value = p.value;
      input.spellcheck = false;
      input.style.width = Math.min(220, Math.max(74, p.value.length * 8 + 35)) + 'px';
      input.title = 'Python 表达式，字符串须保留引号';
    }
    input.dataset.key = p.key;
    input.oninput = () => {
      const marks = paramHolders.get(p.key) || [];
      if (marks.some((m) => !m.find()) || !marks.length)
        return toast('代码结构已改变，请在编辑器中修改参数。');
      editing = true;
      editor.operation(() => {
        for (const m of marks.slice().reverse()) {
          const pos = m.find();
          editor.replaceRange(input.value, pos.from, pos.to, '+parameter');
        }
      });
      editing = false;
      modified();
    };
    input.onkeydown = (e) => {
      if (e.key === 'Enter') execute();
    };
    label.append(input);
    box.append(label);
  });
}
function syncParams() {
  for (const el of $$('#params [data-key]')) {
    const marks = paramHolders.get(el.dataset.key) || [],
      vals = marks
        .map((m) => m.find())
        .filter(Boolean)
        .map((p) => editor.getRange(p.from, p.to));
    const same = vals.length && vals.every((v) => v === vals[0]) && vals.length === marks.length;
    const unusual = !same || vals[0].length > 200 || vals[0].includes('\n');
    el.disabled = !!unusual;
    if (el.tagName === 'SELECT') {
      el.querySelector('option[data-custom]')?.remove();
      if (unusual || !Array.from(el.options).some((opt) => opt.value === vals[0])) {
        const customOption = new Option('已自定义', same ? vals[0] : '');
        customOption.dataset.custom = 1;
        el.append(customOption);
      }
    }
    el.value = unusual ? '' : vals[0];
  }
}
const runIcon = ico('play') + '运行<kbd>Ctrl ↵</kbd>';
let livePref = true;
function choose(a, auto = true) {
  if (changing) return;
  clearTimeout(timer);
  revision++;
  pending = false;
  valid = false;
  waitingChoice = true;
  active = a;
  if (window.innerWidth <= 800) document.body.classList.add('collapsed');
  $('#operation').textContent = a.name;
  $('#operation').title = a.name;
  $('#apiname').textContent = a.api;
  $('#apiname').title = a.api + (a.signature || '');
  $('#detail').title = a.desc;
  $('#live').disabled = !!a.manual;
  $('#live').checked = !a.manual && livePref;
  $$('#list .item').forEach((el) => el.classList.toggle('selected', el.dataset.id === a.id));
  clearError();
  generate(a);
  updateButtons();
  if (a.manual || !auto) {
    $('#status').textContent = '等待运行';
    showMessage(
      'file-code-2',
      a.manual
        ? '请检查代码中的参数、路径和读写操作，再点击「运行」。'
        : '按 Ctrl + Enter 或点击「运行」预览结果。',
    );
  } else execute();
}
function showMessage(icon, text) {
  const notice = $('#notice');
  notice.hidden = false;
  notice.innerHTML = '<div class="center">' + ico(icon) + '<span>' + esc(text) + '</span></div>';
}
function updateButtons() {
  $('#save-result').disabled = changing || busy || !valid || !lastResult?.canApply;
  $('#apply').disabled =
    changing || busy || !valid || !lastResult?.canApply || latestCode.trim() === 'result = df';
  $('#reset').disabled = $('#undo').disabled = changing || busy || !ds?.canUndo;
  $('#run').disabled = changing;
  $('#run').classList.toggle('stop', busy);
  $('#run').innerHTML = busy ? ico('square') + '停止' : runIcon;
  $('#dataset').disabled = $('#import').disabled = $('#file-import').disabled = changing || busy;
}
function clearError() {
  if (errorLine) editor.removeLineClass(errorLine, 'background', 'errorline');
  errorLine = null;
}
function modified() {
  revision++;
  pending = false;
  valid = false;
  clearError();
  clearTimeout(timer);
  updateButtons();
  $('#status').textContent = '代码已更改';
  if ($('#live').checked) timer = setTimeout(() => execute(), 430);
}
editor.on('changes', (_cm, changes) => {
  if (editing) return;
  if (changes.some((c) => c.origin === 'paste')) {
    $('#live').checked = false;
    toast('粘贴后已暂停实时运行，请先检查代码。');
  }
  syncParams();
  modified();
});
$('#live').onchange = (e) => {
  livePref = e.target.checked;
  if (!livePref) {
    clearTimeout(timer);
    pending = false;
  } else if (!valid) execute();
};
$('#run').onclick = async () => {
  if (!busy) return execute();
  pending = false;
  clearTimeout(timer);
  try {
    await api('stop');
  } catch (e) {
    toast(e.message);
  }
};
$('#copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(editor.getValue());
    toast('代码已复制');
  } catch {
    editor.execCommand('selectAll');
    editor.focus();
    toast('按 Ctrl + C 复制代码');
  }
};
$('#restore').onclick = () => choose(active);
function status() {
  const r = lastResult;
  $('#status').innerHTML =
    ico('circle-check') +
    fmt(r.total) +
    ' 行 × ' +
    fmt(r.columns.length) +
    ' 列 <em>·</em><span class="timing">' +
    fmt(r.ms) +
    ' ms</span>';
}
async function execute() {
  clearTimeout(timer);
  if (changing || !active) return;
  if (busy) {
    pending = true;
    return;
  }
  const code = editor.getValue();
  if (!code.trim()) {
    showMessage('code-xml', '在编辑器中输入代码，或从左侧选择操作。');
    return;
  }
  const stamp = ++revision;
  clearError();
  busy = true;
  valid = false;
  updateButtons();
  $('#status').innerHTML = ico('loader-circle') + '正在运行…';
  $('#status svg').classList.add('spin');
  try {
    const r = await api('run', { code });
    if (stamp !== revision) return;
    $('#notice').hidden = true;
    const keep = !waitingChoice;
    chart.assign(r, active.chart, keep);
    latestCode = code;
    lastResult = r;
    valid = true;
    waitingChoice = false;
    $('#text').textContent = r.text || '运行成功，没有控制台输出。';
    $('#hasLog').hidden = !r.text;
    renderGrid(r);
    const initial = active.chart === 'table' || !r.columns.length || !r.canApply ? 'table' : 'chart';
    showTab(r.images.length ? 'chart' : keep ? view : initial);
    status();
    if (records[0]?.code !== code) {
      records.unshift({
        code,
        name: active.name,
        api: active.api,
        when: new Date().toLocaleTimeString('zh-CN'),
        file: ds.name,
        shape: fmt(r.total) + ' × ' + r.columns.length,
        chart: active.chart,
      });
      records.length = Math.min(60, records.length);
    }
  } catch (e) {
    if (stamp !== revision) return;
    const notice = $('#notice');
    notice.hidden = false;
    $('#status').innerHTML = '<span class="error">未生成结果</span>';
    notice.innerHTML =
      '<b class="error">' +
      esc(e.line ? '第 ' + e.line + ' 行 · ' : '') +
      esc(e.message) +
      '</b>' +
      (e.trace
        ? '<details><summary>查看错误详情</summary><pre>' + esc(e.trace) + '</pre></details>'
        : '');
    if (e.line) errorLine = editor.addLineClass(e.line - 1, 'background', 'errorline');
  } finally {
    busy = false;
    updateButtons();
    if (pending) {
      pending = false;
      execute();
    }
  }
}

function renderGrid(r) {
  const grid = $('.grid');
  const cells = r.columns
    .map(
      (c) =>
        '<th class="' +
        (c.numeric ? 'num' : '') +
        '">' +
        esc(c.name) +
        '<small>' +
        esc(c.type) +
        '</small></th>',
    )
    .join('');
  const body = r.rows
    .map(
      (row, i) =>
        '<tr><td>' +
        esc(r.index[i]) +
        '</td>' +
        row
          .map(
            (v, j) =>
              '<td title="' +
              esc(v) +
              '" class="' +
              (r.columns[j].numeric ? 'num ' : '') +
              (v === null ? 'na' : '') +
              '">' +
              (v === null ? 'NA' : esc(v)) +
              '</td>',
          )
          .join('') +
        '</tr>',
    )
    .join('');
  grid.innerHTML =
    '<table><thead><tr><th>' +
    esc(r.hasIndex ? r.indexName : '#') +
    '</th>' +
    cells +
    '</tr></thead><tbody>' +
    body +
    '</tbody></table>';
  grid.scrollTop = 0;
  const page = Math.floor(r.offset / 100) + 1,
    pages = Math.max(1, Math.ceil(r.total / 100));
  const pager = $('.pager');
  pager.innerHTML =
    '共 ' +
    fmt(r.total) +
    ' 行 · ' +
    r.columns.length +
    ' 列<div class="space"></div>' +
    '<button class="icon" id="prev" title="上一页">' +
    ico('chevron-left') +
    '</button>' +
    page +
    ' / ' +
    fmt(pages) +
    '<button class="icon" id="next" title="下一页">' +
    ico('chevron-right') +
    '</button>';
  $('#prev').disabled = page === 1;
  $('#next').disabled = page >= pages;
  async function go(offset) {
    if (!valid) return;
    const stamp = revision;
    try {
      const data = await api('page', { offset, limit: 100 });
      if (stamp === revision) renderGrid(data);
    } catch (e) {
      toast(e.message);
    }
  }
  $('#prev').onclick = () => go(r.offset - 100);
  $('#next').onclick = () => go(r.offset + 100);
}
function showTab(tab) {
  view = tab;
  for (const btn of $$('#tabs button')) {
    const enabled = btn.dataset.tab === tab;
    btn.classList.toggle('active', enabled);
    $('#' + btn.dataset.tab).hidden = !enabled;
  }
  if (tab === 'chart' && chart.type !== 'images') requestAnimationFrame(() => chart.plot.resize());
}
$$('#tabs button').forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));
$('#focus').onclick = () => {
  const focus = document.body.classList.toggle('focus');
  $('#focus').innerHTML = ico(focus ? 'minimize-2' : 'maximize-2');
  $('#focus').title = focus ? '退出放大 (Esc)' : '放大结果区';
};
$('#collapse').onclick = $('#expand').onclick = () => document.body.classList.toggle('collapsed');
if (window.innerWidth <= 800) document.body.classList.add('collapsed');
let dragStart = null;
$('#splitter').onpointerdown = (e) => {
  dragStart = { point: e.clientY, size: $('#codecard').offsetHeight };
  $('#splitter').setPointerCapture(e.pointerId);
  document.body.style.userSelect = 'none';
};
$('#splitter').onpointermove = (e) => {
  if (!dragStart) return;
  const limit = innerHeight - $('#codecard').getBoundingClientRect().top - 340;
  $('#codecard').style.height =
    Math.max(175, Math.min(limit, dragStart.size + e.clientY - dragStart.point)) + 'px';
};
$('#splitter').onlostpointercapture = () => {
  dragStart = null;
  document.body.style.userSelect = '';
};
$('#splitter').ondblclick = () => ($('#codecard').style.height = '');
new ResizeObserver(() => editor.refresh()).observe($('.code-area'));
document.addEventListener('keydown', (e) => {
  if ($('#dialog').open) return;
  if (e.key === 'Escape') {
    closeMenus();
    if (document.body.classList.contains('focus')) $('#focus').click();
  }
  if (e.key === '/' && !['TEXTAREA', 'INPUT', 'SELECT'].includes(e.target.tagName)) {
    e.preventDefault();
    document.body.classList.remove('collapsed');
    $(fileManager.visible() ? '#file-search' : '#search').focus();
  }
});

function initDataset(data, op = 'init', keep = false) {
  const start = op === 'demo' || (op === 'init' && !data.sourceId && !data.canUndo);
  ds = data;
  fileManager.datasetChanged(op);
  $('#shape').textContent = fmt(ds.size[0]) + ' 行 × ' + fmt(ds.size[1]) + ' 列';
  $('#engine').textContent = 'pandas ' + ds.version;
  if (!keep) {
    $('#search').value = '';
    $('#family').value = '';
    all = false;
    groupOpen = start ? '分组聚合' : '数据查看';
  }
  const old = active;
  active = start
    ? ds.recipes.find((a) => a.id === 'group_sum') || source
    : keep
      ? ds.recipes.find((a) => a.id === old?.id) || source
      : source;
  renderList(true);
  choose(active);
  refreshLibrary();
}
async function change(op, args = {}, keep = false) {
  if (busy || changing) return toast('请等待本次运行结束');
  clearTimeout(timer);
  changing = true;
  revision++;
  updateButtons();
  const statusBefore = $('#status').textContent;
  $('#status').textContent = '正在更新…';
  try {
    const data = await api(op, args);
    changing = false;
    initDataset(data, op, keep);
    toast(
      {
        apply: '结果已应用到 df，可以继续处理',
        undo: '已撤销上一步',
        reset: '已还原导入时的数据',
        demo: '已载入示例数据',
        load: '导入完成，原始数据已保留在文件管理器中',
        open_file: args.second ? '已设为副表 df2' : '已打开「' + ds.name + '」，可以继续处理',
        clear_second: '已移除副表',
        switch_sheet: '已切换工作表',
      }[op],
    );
  } catch (e) {
    $('#status').textContent = statusBefore;
    modal(
      '未能更新数据',
      '<p class="error">' + esc(e.message) + '</p><p class="note">已保留原有工作数据。</p>',
    );
  } finally {
    changing = false;
    updateButtons();
  }
}
$('#apply').onclick = () => change('apply');
$('#undo').onclick = () => change('undo');
$('#reset').onclick = () =>
  confirmAction('还原数据', '还原至打开时的主表并清空撤销记录。已保存的文件不受影响。', '还原', () =>
    change('reset'),
  );
$('#dataset').onclick = () => {
  const items = [
    '主表 df · ' + ds.name + ' （' + ds.size.join(' × ') + '）',
    ['查看当前数据', 'table-2', () => choose(source)],
    ['文件管理器', 'folder-open', () => fileManager.show(true)],
    ['替换主表', 'folder-open', () => pickFile(false)],
  ];
  if (ds.sheets.length) {
    items.push(
      null,
      '工作表',
      ...ds.sheets.map((name) => [
        name,
        'sheet',
        () => replaceMain(() => change('switch_sheet', { sheet: name })),
        name === ds.sheet,
      ]),
    );
  }
  items.push(
    null,
    ds.name2 ? '副表 df2 · ' + ds.name2 + ' （' + ds.size2.join(' × ') + '）' : '副表 df2 · 尚未导入',
    [ds.name2 ? '替换副表' : '导入副表', 'file-plus-2', () => pickFile(true)],
  );
  if (ds.name2)
    items.push(
      ['预览副表', 'table-2', () => choose({ ...source, name: '查看副表', code: 'result = df2' })],
      ['移除副表', 'x', () => change('clear_second', {}, true)],
    );
  items.push(null, ['载入示例数据', 'database', () => replaceMain(() => change('demo'))]);
  menu('sources', items);
};
function replaceMain(callback) {
  if (ds.canUndo && !fileManager.hasSavedWork())
    confirmAction(
      '切换主表',
      '切换会清空撤销记录。要保留当前工作表，请取消后先点击「保存结果」。',
      '继续切换',
      callback,
    );
  else callback();
}
let second = false;
function pickFile(asSecond) {
  second = asSecond;
  $('#file').value = '';
  $('#file').click();
}
function upload(file, asSecond) {
  if (!file) return;
  closeDialog();
  const data = new FormData();
  data.append('file', file);
  data.append('second', asSecond ? '1' : '0');
  if (asSecond) change('load', data, true);
  else replaceMain(() => change('load', data));
}
$('#file').onchange = (e) => upload(e.target.files[0], second);
$('#import').onclick = () => {
  modal(
    '导入数据',
    '<button class="drop" id="pick">' +
      ico('file-up') +
      '点击选择文件，或拖放到这里<small>CSV、TSV、Excel、JSON、Parquet、Feather、ORC</small></button>' +
      '<div class="row"><label><input name="target" type="radio" value="main" checked> 主表 df</label>' +
      '<label><input name="target" type="radio" value="second"> 副表 df2（合并 / 关联）</label></div>' +
      '<p class="note">导入后会在本机文件管理器里保留原始数据，单次导入上限 256 MB。Excel 默认读取首张工作表，可从顶部数据菜单切换主表的工作表。</p>',
  );
  const asSecondary = () => $('input[name=target]:checked').value === 'second';
  $('#pick').onclick = () => pickFile(asSecondary());
  $('#pick').ondragover = (e) => e.preventDefault();
  $('#pick').ondrop = (e) => {
    e.preventDefault();
    upload(e.dataTransfer.files[0], asSecondary());
  };
};
window.addEventListener('dragover', (e) => e.preventDefault());
window.addEventListener('drop', (e) => {
  e.preventDefault();
  if (!$('#dialog').open) upload(e.dataTransfer.files[0], false);
});
$('#export').onclick = () => {
  const formats = {
    csv: 'CSV 文件',
    xlsx: 'Excel 工作簿',
    json: 'JSON 文件',
    parquet: 'Parquet 文件',
    tsv: 'TSV 文件',
  };
  menu('formats', [
    valid ? '完整结果 · ' + fmt(lastResult.total) + ' 行' : '请先运行代码',
    ...Object.entries(formats).map(([format, name]) => [
      name,
      format === 'xlsx' ? 'file-spreadsheet' : 'file-text',
      valid ? () => exportData(format) : null,
    ]),
    null,
    [
      '代码 (.py)',
      'file-code-2',
      () =>
        save(
          new Blob(
            [
              'import pandas as pd\nimport numpy as np\nimport matplotlib.pyplot as plt\n\n# 请先将数据读入 df，需要副表时请定义 df2。\n' +
                editor.getValue() +
                '\n',
            ],
            { type: 'text/plain;charset=utf-8' },
          ),
          'pandas_operation.py',
        ),
    ],
  ]);
};
async function exportData(format) {
  const name = ds.name.replace(/\.[^.]+$/, '') + '_结果.' + format;
  try {
    save(await api('export', { format }), name);
    toast('已生成 ' + name);
  } catch (e) {
    toast(e.message);
  }
}
$('#history').onclick = () => {
  modal(
    '运行记录',
    records.length
      ? '<p class="note">保留本次会话最近 60 段代码。载入后可在当前数据上重新运行。</p>' +
          records
            .map(
              (r, i) =>
                '<div class="history"><div class="row"><b>' +
                esc(r.name) +
                '</b><span>' +
                esc(r.when) +
                '</span><div class="space"></div><button class="border load" data-index="' +
                i +
                '">载入代码</button></div>' +
                '<small>' +
                esc(r.file) +
                ' · ' +
                esc(r.shape) +
                '</small><pre>' +
                esc(r.code) +
                '</pre></div>',
            )
            .join('')
      : '还没有成功运行的代码。',
  );
  $$('.load').forEach(
    (el) =>
      (el.onclick = () => {
        const r = records[el.dataset.index];
        choose(
          { ...custom, code: r.code, chart: r.chart, manual: true, name: r.name, api: r.api },
          false,
        );
        closeDialog();
      }),
  );
};
$('#detail').onclick = () => {
  const fn = library.find((a) => a.api === active.api || a.api === 'DataFrame.' + active.api);
  modal(
    active.name,
    '<p>' +
      esc(active.desc) +
      '</p><pre>' +
      esc(fn ? fn.api + (fn.signature || '') : active.api) +
      '</pre>' +
      (active.params.length
        ? '<h3>可调参数</h3><p>' + active.params.map((p) => esc(p.label)).join('、') + '</p>'
        : '') +
      '<p class="note">可在编辑器中增加可选参数或编写多行 Python 代码。按 Ctrl + Enter 运行。</p>',
  );
};
$('#help').onclick = () =>
  modal(
    '使用 PandaLab',
    '<h3>1　选择数据</h3><p>从示例开始，或点「导入数据」选择本地文件。主表叫 df，关联时可另加一张副表 df2。顶部文件名可打开数据菜单。</p>' +
      '<h3>2　选择操作，实时预览</h3><p>在左侧按分类浏览，按 / 搜索。点击操作后可用下拉框调参数，也可直接改 Python。df、df2、pd、np、plt 已预置，输出取最后的表达式、result 或修改后的 df。</p>' +
      '<h3>3　继续处理或保存</h3><p>每次预览使用当前工作数据的副本。点「应用结果」把预览变成下一步的 df，可撤销最近 20 步。原文件不会因应用结果而改变。图表最多预览 2,000 行，数据表分页查看，导出结果包含全部行。</p>' +
      '<h3>4　管理本机文件</h3><p>导入的表格会自动保存在「文件管理器」。点「保存结果」或按 Ctrl + S 将预览另存一份。选「保存并打开」直接处理新表，也可随时从侧栏点选文件。文件右侧的更多菜单可改名、删除或设为副表。</p>' +
      '<h3>快捷操作</h3><p>Ctrl + Enter 运行，Ctrl + Space 补全，拖动面板间的横线调整高度。复制的代码粘贴后暂停自动运行。</p>' +
      '<h3>本地执行</h3><p>编辑器具有本机 Python 权限，请只运行可信代码。带铅笔图标的 API 需要检查参数、文件路径或依赖后手动运行。文件管理器保存在本机，未保存的处理步骤和代码不会跨会话保留。</p>',
  );
async function boot() {
  try {
    if (!auth) throw new Error('请双击「启动 PandaLab.cmd」打开带凭据的本地窗口。');
    const data = await api('init');
    $('#boot').hidden = true;
    initDataset(data);
    setInterval(
      () =>
        api('ping').catch(() => {
          $('#engine').textContent = '连接断开，请重新启动';
          $('.dot').style.background = '#c34c41';
        }),
      30000,
    );
  } catch (e) {
    $('#boot').hidden = false;
    $('#boot b').textContent = '启动未完成';
    $('#boot span').textContent = e.message;
    console.error(e);
  }
}
boot();
