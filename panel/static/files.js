'use strict';

// Store only descriptors in the browser. The Python worker saves its complete
// DataFrame by preview ID, never the current page or the chart sample.
function setupFiles() {
  let requestId = 0;
  let savedWork = null;
  const find = (id) => ds?.files?.find((f) => f.id === id);
  const visible = () => !$('#files-pane').hidden;
  const dimensions = (rows, cols) => fmt(rows) + ' 行 · ' + fmt(cols) + ' 列';
  const mark = (kind) =>
    '<span class="file-mark ' +
    (kind === 'raw' ? 'raw' : '') +
    '">' +
    ico(kind === 'raw' ? 'file-spreadsheet' : 'table-2') +
    '</span>';
  const errorText = (e) => e.message.replace(/^(ValueError|TypeError|OSError): /, '');

  function show(on, refresh = true) {
    $('#ops-pane').hidden = on;
    $('#files-pane').hidden = !on;
    $('#ops-toggle').setAttribute('aria-pressed', String(!on));
    $('#files-toggle').setAttribute('aria-pressed', String(on));
    if (on) {
      document.body.classList.remove('collapsed');
      render();
      if (refresh) reload();
    }
  }

  function syncNames() {
    const main = find(ds.sourceId),
      second = find(ds.secondaryId);
    if (main) ds.name = main.name;
    if (second) ds.name2 = second.name;
    $('#filename').textContent = ds.name;
    $('#dataset').title =
      '主表 df · ' + ds.name + ' ' + ds.size.join(' × ') + (ds.name2 ? '\n副表 df2 · ' + ds.name2 : '');
  }

  function receive(data) {
    ds.files = data.files;
    ds.fileError = data.fileError;
    syncNames();
    render();
  }

  async function reload() {
    const seq = ++requestId;
    try {
      const data = await api('files');
      if (seq === requestId) receive(data);
    } catch (e) {
      if (seq === requestId) toast(errorText(e));
    }
  }

  function datasetChanged(op) {
    requestId++;
    if (!['clear_second'].includes(op)) savedWork = null;
    syncNames();
    if (op === 'open_file' || op === 'load') {
      $('#file-search').value = '';
      show(false);
    }
    render();
  }

  function render() {
    const list = $('#file-list');
    const q = $('#file-search').value.trim().toLocaleLowerCase();
    const entries = ds.files || [];
    const filtered = entries.filter((f) => f.name.toLocaleLowerCase().includes(q));
    $('#file-count').textContent = '本机保存 · ' + fmt(entries.length) + ' 份数据';
    $('#files-toggle').title = '文件管理器 · ' + fmt(entries.length) + ' 份数据';
    list.replaceChildren();
    if (ds.fileError) {
      list.innerHTML = '<div class="file-empty">' + ico('circle-alert') + esc(ds.fileError) + '</div>';
      return;
    }
    if (q && !filtered.length) {
      list.innerHTML = '<div class="file-empty">' + ico('search') + '没有找到匹配的文件</div>';
      return;
    }
    for (const [kind, title] of [
      ['saved', '处理结果'],
      ['raw', '原始数据'],
    ]) {
      const group = filtered.filter((f) => f.kind === kind);
      if (q && !group.length) continue;
      const head = document.createElement('div');
      head.className = 'file-heading';
      head.innerHTML = title + '<span>' + group.length + '</span>';
      list.append(head);
      if (!group.length) {
        const hint = document.createElement('div');
        hint.className = 'file-empty';
        hint.innerHTML =
          kind === 'saved'
            ? ico('folder-open') + '点击「保存结果」保留当前表格<br>下次可以从这里接着处理'
            : ico('file-up') + '导入的表格会自动保留在这里<button>导入数据</button>';
        if (kind === 'raw') hint.querySelector('button').onclick = () => $('#import').click();
        list.append(hint);
      }
      for (const file of group) {
        const current = ds.sourceId === file.id,
          secondary = ds.secondaryId === file.id;
        const role = current
          ? secondary
            ? '主 / 副表'
            : ds.canUndo
              ? '来源'
              : '主表'
          : secondary
            ? '副表'
            : '';
        const entry = document.createElement('div');
        entry.className = 'file-entry' + (current ? ' current' : '');
        entry.dataset.id = file.id;
        const button = document.createElement('button');
        button.className = 'open-file';
        button.innerHTML =
          mark(kind) +
          '<span class="file-copy"><span class="file-label"><strong>' +
          esc(file.name) +
          '</strong>' +
          (role ? '<em>' + role + '</em>' : '') +
          '</span><small>' +
          dimensions(file.rows, file.cols) +
          '</small></span>';
        button.title =
          '打开 ' +
          file.name +
          '\n' +
          dimensions(file.rows, file.cols) +
          (file.note ? '\n' + file.note : '');
        button.onclick = () => openFile(file);
        const more = document.createElement('button');
        more.className = 'icon file-more';
        more.setAttribute('aria-label', file.name + ' 更多操作');
        more.title = '查看详情、设为副表、重命名或删除';
        more.innerHTML = ico('ellipsis');
        more.onclick = () => details(file);
        entry.append(button, more);
        list.append(entry);
      }
    }
  }

  function openFile(file, second = false, justSaved = false) {
    if (busy || changing) return toast('请等待当前操作结束');
    const open = () => change('open_file', { id: file.id, second }, second);
    if (!second && !justSaved) replaceMain(open);
    else open();
  }

  function details(file) {
    const parent = find(file.parent);
    const source = parent
      ? '<p>来源　<button class="file-origin">' + esc(parent.name) + '</button></p>'
      : '';
    modal(
      '文件详情',
      '<div class="file-detail">' +
        mark(file.kind) +
        '<div><b class="file-dialog-name">' +
        esc(file.name) +
        '</b><small>' +
        dimensions(file.rows, file.cols) +
        '</small></div></div>' +
        source +
        (file.note ? '<p>操作　' + esc(file.note) + '</p>' : '') +
        (file.sheet ? '<p>工作表　' + esc(file.sheet) + '</p>' : '') +
        '<p class="note">' +
        (file.kind === 'raw' ? '导入于 ' : '保存于 ') +
        esc(new Date(file.created).toLocaleString('zh-CN')) +
        '</p>' +
        '<div class="file-dialog-actions"><button class="danger" id="file-delete">' +
        ico('trash-2') +
        '删除</button>' +
        '<button class="border" id="file-rename">重命名</button><button class="border" id="file-second">设为副表</button>' +
        '<button class="primary" id="file-open">打开</button></div>',
    );
    if (parent) $('.file-origin').onclick = () => details(parent);
    $('#file-rename').onclick = () => nameDialog(file);
    $('#file-delete').onclick = () =>
      confirmAction(
        '删除本机副本',
        '删除「' +
          file.name +
          '」在文件管理器中的副本？不会改动外部原文件、已打开的工作数据和其他保存版本。此操作无法撤销。',
        '删除',
        async () => {
          requestId++;
          try {
            const data = await api('delete_file', { id: file.id });
            receive(data);
            toast('已从文件管理器删除');
          } catch (e) {
            toast(errorText(e));
            reload();
          }
        },
      );
    $('#file-open').onclick = () => {
      closeDialog();
      openFile(file);
    };
    $('#file-second').onclick = () => {
      closeDialog();
      openFile(file, true);
    };
  }

  function suggestedName() {
    const base = ds.name.replace(
      /\.(csv|txt|tsv|xlsx|xlsm|json|jsonl|ndjson|parquet|pq|feather|orc)$/i,
      '',
    );
    const action = active.id === 'source' ? '处理版' : active.name;
    const stem = (base + '_' + action).replace(/[<>:"/\\|?*]/g, '_').slice(0, 210);
    const used = new Set((ds.files || []).map((f) => f.name.toLowerCase()));
    let name = stem,
      num = 2;
    while (used.has(name.toLowerCase())) name = stem + ' (' + num++ + ')';
    return name;
  }

  function nameDialog(file = null) {
    const rename = !!file;
    if (!rename && $('#save-result').disabled) return toast('请先运行并生成表格结果');
    const initial = rename ? file.name : suggestedName();
    const dim = rename
      ? dimensions(file.rows, file.cols)
      : dimensions(lastResult.total, lastResult.columns.length);
    const preview = lastResult?.previewId;
    const currentData = ds;
    modal(
      rename ? '重命名' : '保存到文件管理器',
      '<form id="file-form"><div class="save-caption">' +
        mark(file?.kind || 'saved') +
        '<div><b class="file-dialog-name">' +
        esc(rename ? file.name : active.name) +
        '</b><small>' +
        dim +
        (rename ? '' : ' · 来源 ' + esc(ds.name)) +
        '</small></div></div>' +
        '<label for="save-name">文件名</label><input id="save-name" class="field" required maxlength="255" autocomplete="off">' +
        '<div id="file-error" role="alert"></div>' +
        (rename
          ? ''
          : '<p class="note">保存完整表格，保留索引和数据类型。原始数据不变。选择「保存并打开」可用新表继续处理。</p>') +
        '<div class="file-dialog-actions"><button type="button" id="cancel" class="plain">取消</button>' +
        '<button type="submit" class="' +
        (rename ? 'primary' : 'border') +
        '" id="save-confirm">' +
        (rename ? '确认重命名' : '保存') +
        '</button>' +
        (rename ? '' : '<button type="submit" class="primary" id="save-open">保存并打开</button>') +
        '</div></form>',
    );
    $('#cancel').onclick = closeDialog;
    const field = $('#save-name'),
      form = $('#file-form'),
      err = $('#file-error');
    field.value = initial;
    field.focus();
    field.select();
    form.onsubmit = async (e) => {
      e.preventDefault();
      const name = field.value.trim(),
        openAfter = e.submitter?.id === 'save-open';
      if (!name) {
        err.textContent = '请输入文件名';
        field.focus();
        return;
      }
      const submit = e.submitter || $('#save-confirm');
      if (submit.disabled) return;
      const text = submit.textContent;
      const controls = form.querySelectorAll('input,button');
      controls.forEach((x) => (x.disabled = true));
      err.textContent = '';
      submit.textContent = '正在保存…';
      requestId++;
      try {
        const data = rename
          ? await api('rename_file', { id: file.id, name })
          : await api('save_file', {
              name,
              previewId: preview,
              note: active.name,
              secondary: latestCode.trim() === 'result = df2',
            });
        if (currentData !== ds) return;
        if (!rename && latestCode.trim() === 'result = df') savedWork = data.item.id;
        $('#file-search').value = '';
        receive(data);
        if (!form.isConnected || !$('#dialog').open) return;
        closeDialog();
        if (openAfter) return openFile(data.item, false, true);
        show(true, false);
        const row = $$('.file-entry').find((el) => el.dataset.id === data.item.id);
        row?.scrollIntoView({ block: 'nearest' });
        row?.querySelector('button')?.focus({ preventScroll: true });
        toast(rename ? '已重命名' : '已保存「' + data.item.name + '」，点击文件即可继续处理');
      } catch (ex) {
        controls.forEach((x) => (x.disabled = false));
        submit.textContent = text;
        err.textContent = errorText(ex);
        field.focus();
      }
    };
  }

  $('#files-toggle').onclick = () => show(true);
  $('#ops-toggle').onclick = () => show(false);
  $('#file-search').oninput = render;
  $('#file-refresh').onclick = reload;
  $('#file-import').onclick = () => $('#import').click();
  $('#save-result').onclick = () => nameDialog();
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      if (!$('#dialog').open && ds) nameDialog();
    }
  });
  return { show, visible, datasetChanged, hasSavedWork: () => !!find(savedWork) };
}
