'use strict';

const plots = {
  bar: ['柱状图', 'chart-column'],
  line: ['折线图', 'chart-line'],
  area: ['面积图', 'chart-area'],
  pie: ['环形图', 'chart-pie'],
  scatter: ['散点图', 'chart-scatter'],
  hist: ['直方图', 'chart-no-axes-column'],
  horizontal: ['条形图', 'chart-bar'],
  images: ['Python 图像', 'image'],
};
const palette = ['#079e83', '#437cec', '#f3aa4b', '#8867d8', '#dc657d', '#51b5c5', '#93c35a', '#77859f'];

class Preview {
  constructor() {
    this.settings = { labels: true, grid: true, group: false, color: palette[0], bins: 12 };
    this.plot = echarts.init($('#plot'));
    this.resize = new ResizeObserver(() => {
      if ($('#plot').clientHeight) this.plot.resize();
    });
    this.resize.observe($('#plot'));
    $('#type').onclick = () =>
      menu(
        'types',
        Object.entries(plots)
          .filter(([k]) => k !== 'images' || this.result.images.length)
          .map(([k, [name, icon]]) => [name, icon, () => this.changeType(k), k === this.type]),
      );
    $('#x').onchange = $('#y').onchange = () => this.draw();
    $('#savechart').onclick = () => {
      if (this.type === 'images') {
        this.result.images.forEach((img, i) =>
          save('data:image/png;base64,' + img, '绘图-' + (i + 1) + '.png'),
        );
      } else {
        save(
          this.plot.getDataURL({ pixelRatio: 2, backgroundColor: '#fff' }),
          plots[this.type][0] + '.png',
        );
      }
    };
    $('#chartconfig').onclick = () => this.configure();
  }
  assign(r, preferred, keep) {
    const oldX = $('#x').value,
      oldY = $('#y').value,
      old = this.result;
    this.result = r;
    const same =
      keep &&
      old &&
      r.columns.map((c) => c.name).join('\0') === old.columns.map((c) => c.name).join('\0');
    const options = r.columns.map((c, i) => [i, c.name]);
    const num = r.columns.findIndex((c) => c.numeric),
      category = r.columns.findIndex((c) => !c.numeric);
    const nextNum = r.columns.findIndex((c, i) => c.numeric && i > num);
    const scatter = preferred === 'scatter' && nextNum !== -1;
    options.unshift([-1, r.indexName]);
    setOptions(
      $('#x'),
      options,
      same
        ? oldX
        : scatter
          ? num
          : r.hasIndex && (category < 0 || r.columns.length === 1)
            ? -1
            : category,
    );
    setOptions(
      $('#y'),
      [...options, [-2, '记录数']],
      same ? oldY : scatter ? nextNum : num < 0 ? -2 : num,
    );
    this.changeType(
      r.images.length
        ? 'images'
        : same && this.type !== 'images'
          ? this.type
          : plots[preferred]
            ? preferred
            : r.total > 32
              ? 'line'
              : 'bar',
    );
  }
  changeType(type) {
    const [name, icon] = plots[type];
    this.type = type;
    $('#type').innerHTML = ico(icon) + name + ico('chevron-down');
    $('#images').hidden = type !== 'images';
    $('#plot').hidden = type === 'images';
    $('#xlabel').hidden = ['images', 'hist'].includes(type);
    $('#ylabel').hidden = $('#chartconfig').hidden = type === 'images';
    $('#ylabel').firstChild.textContent = type === 'hist' ? '数据列' : type === 'pie' ? '数值' : 'Y 轴';
    $('#xlabel').firstChild.textContent = type === 'pie' ? '类别' : 'X 轴';
    $('#sample').textContent =
      type !== 'images' && this.result.total > this.result.chartRows.length
        ? '前 ' + fmt(this.result.chartRows.length) + ' 行'
        : '';
    if (type === 'images') {
      $('#images').replaceChildren(
        ...this.result.images.map((img) => {
          const el = new Image();
          el.src = 'data:image/png;base64,' + img;
          el.alt = 'Python 绘图';
          return el;
        }),
      );
    } else this.draw();
  }
  configure() {
    const s = this.settings;
    const toggles = [
      ['labels', '显示数值标签（最多 32 项）'],
      ['grid', '显示网格线'],
      ['group', '相同 X 轴类别合并求和'],
    ];
    modal(
      '图表设置',
      '<h3>主色</h3><div class="row">' +
        palette
          .map(
            (hex, i) =>
              '<button class="swatch ' +
              (hex === s.color ? 'current' : '') +
              '" aria-label="颜色 ' +
              (i + 1) +
              '" style="background:' +
              hex +
              '" data-color="' +
              hex +
              '"></button>',
          )
          .join('') +
        '</div>' +
        toggles
          .map(
            ([k, label]) =>
              '<div class="row"><label class="toggle"><input type="checkbox" id="opt-' +
              k +
              '" ' +
              (s[k] ? 'checked' : '') +
              '><span></span>' +
              label +
              '</label></div>',
          )
          .join('') +
        (this.type === 'hist'
          ? '<label class="row">分箱数<input class="field" id="bins" type="number" min="2" max="80" value="' +
            s.bins +
            '"></label>'
          : '') +
        '<p class="note">设置仅影响当前图表的展示，不改变数据表或导出内容。</p>',
    );
    for (const el of $$('.swatch'))
      el.onclick = () => {
        $$('.swatch').forEach((x) => x.classList.toggle('current', x === el));
        s.color = el.dataset.color;
        this.draw();
      };
    for (const [k] of toggles)
      $('#opt-' + k).onchange = (e) => {
        s[k] = e.target.checked;
        this.draw();
      };
    if ($('#bins'))
      $('#bins').onchange = (e) => {
        s.bins = Math.min(80, Math.max(2, parseInt(e.target.value) || 12));
        e.target.value = s.bins;
        this.draw();
      };
  }
  draw() {
    const r = this.result;
    if (!r || this.type === 'images') return;
    const cfg = this.settings,
      type = this.type,
      x = +$('#x').value,
      y = +$('#y').value;
    const scatter = type === 'scatter',
      pie = type === 'pie',
      hist = type === 'hist',
      horizontal = type === 'horizontal';
    const field = (i) => (i === -1 ? r.indexName : i === -2 ? '记录数' : r.columns[i]?.name);
    const extract = (row, i, j) => (j === -1 ? r.chartIndex[i] : j === -2 ? 1 : row[j]);
    const number = (n) => (n == null || n === '' || !Number.isFinite(Number(n)) ? null : Number(n));
    let pairs = r.chartRows.map((row, i) => [extract(row, i, x) ?? '空值', number(extract(row, i, y))]);
    let data = pairs.filter((a) => a[1] != null);
    const empty = (msg) => {
      this.plot.clear();
      this.plot.setOption({
        title: {
          text: msg,
          left: 'center',
          top: '43%',
          textStyle: { fontSize: 14, fontWeight: 'normal', color: '#6b798b' },
        },
      });
    };
    if (!pairs.length) return empty('没有可绘制的记录');
    if (!data.length) return empty('请为 Y 轴选择数值列或记录数');
    if (hist) {
      const values = data.map((a) => a[1]),
        min = Math.min(...values),
        max = Math.max(...values);
      const width = (max - min) / cfg.bins;
      const list = Array.from({ length: width ? cfg.bins : 1 }, (_, i) => [fmt(min + width * i), 0]);
      for (const v of values)
        list[width ? Math.min(cfg.bins - 1, Math.floor((v - min) / width)) : 0][1]++;
      pairs = list;
    } else if ((cfg.group || pie || y === -2) && !scatter) {
      const groups = new Map();
      for (const [k, v] of data) groups.set(k, (groups.get(k) || 0) + v);
      pairs = Array.from(groups);
    }
    const font = '"Segoe UI","Microsoft YaHei UI",sans-serif';
    const base = {
      textStyle: { fontFamily: font, color: '#657285' },
      animationDuration: 300,
      animationDurationUpdate: 230,
      tooltip: {
        trigger: pie || scatter ? 'item' : 'axis',
        renderMode: 'richText',
        confine: true,
        backgroundColor: '#182636',
        borderWidth: 0,
        padding: [9, 13],
        textStyle: { color: '#fff', fontSize: 12 },
        axisPointer: {
          type: ['bar', 'horizontal', 'hist'].includes(type) ? 'shadow' : 'line',
          shadowStyle: { color: '#8295aa10' },
        },
      },
    };
    if (pie) {
      if (pairs.some((a) => a[1] < 0) || !pairs.some((a) => a[1] > 0))
        return empty('环形图需要非负数值，且总和大于 0');
      const parts = pairs.sort((a, b) => b[1] - a[1]);
      if (parts.length > 12) parts.push(['其他（汇总）', parts.splice(11).reduce((s, a) => s + a[1], 0)]);
      this.plot.setOption(
        {
          ...base,
          color: [cfg.color, ...palette.filter((c) => c !== cfg.color)],
          series: [
            {
              type: 'pie',
              radius: ['39%', '69%'],
              itemStyle: { borderColor: 'white', borderWidth: 2, borderRadius: 4 },
              label: { show: cfg.labels, formatter: '{b}  {d}%', fontSize: 12, color: '#526070' },
              labelLine: { length: 12, length2: 10 },
              data: parts.map(([k, v]) => ({ name: String(k), value: v })),
            },
          ],
        },
        true,
      );
      return;
    }
    const dense = pairs.length > 42;
    const category = {
      type: 'category',
      data: pairs.map((a) => String(a[0])),
      axisTick: { show: false },
      axisLabel: {
        margin: 14,
        fontSize: 12,
        color: '#546278',
        hideOverlap: true,
        width: horizontal ? 117 : 94,
        overflow: 'truncate',
      },
      axisLine: { show: true, lineStyle: { color: '#dce3e9' } },
    };
    const metric = {
      type: 'value',
      splitNumber: 5,
      axisLabel: { margin: 12, fontSize: 12, color: '#728095', formatter: (n) => fmt(n) },
      splitLine: { show: cfg.grid, lineStyle: { type: [4, 4], color: '#e4e9ef' } },
    };
    const xy = scatter && pairs.every((a) => number(a[0]) !== null);
    const labels = cfg.labels && pairs.length <= 32 && !scatter;
    const line = ['line', 'area'].includes(type);
    const tint = echarts.color.lift(cfg.color, -0.11);
    const gradient = new echarts.graphic.LinearGradient(0, 0, horizontal ? 1 : 0, horizontal ? 0 : 1, [
      { offset: 0, color: horizontal ? tint : cfg.color },
      { offset: 1, color: horizontal ? cfg.color : tint },
    ]);
    const series = {
      name: hist ? '记录数' : field(y),
      type: scatter ? 'scatter' : line ? 'line' : 'bar',
      data: scatter ? pairs.map(([k, v], i) => [xy ? +k : i, v]) : pairs.map((a) => a[1]),
      itemStyle: {
        color: line || scatter ? cfg.color : gradient,
        borderRadius: horizontal ? [0, 5, 5, 0] : [5, 5, 0, 0],
      },
      barWidth: hist ? '95%' : '52%',
      barMaxWidth: 72,
      label: {
        show: labels,
        position: horizontal ? 'right' : 'top',
        distance: 9,
        fontSize: 12,
        fontWeight: 550,
        color: '#425169',
        formatter: (d) => fmt(d.value),
      },
      labelLayout: { hideOverlap: true },
      symbolSize: scatter ? (dense ? 6 : 11) : 7,
      showSymbol: !dense,
      symbol: 'circle',
      lineStyle: { width: 2.7 },
      areaStyle:
        type === 'area'
          ? {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: cfg.color + '70' },
                { offset: 1, color: cfg.color + '09' },
              ]),
            }
          : undefined,
    };
    this.plot.setOption(
      {
        ...base,
        grid: {
          left: 22,
          top: 30,
          bottom: dense ? 52 : 22,
          right: horizontal && labels ? 91 : 30,
          containLabel: true,
        },
        xAxis: horizontal || xy ? metric : category,
        yAxis: horizontal ? { ...category, inverse: true } : metric,
        dataZoom: dense
          ? [
              {
                type: 'inside',
                filterMode: 'filter',
                zoomOnMouseWheel: 'ctrl',
                ...(horizontal ? { yAxisIndex: 0 } : { xAxisIndex: 0 }),
              },
              {
                type: 'slider',
                height: 16,
                bottom: 7,
                left: 80,
                right: 32,
                brushSelect: false,
                showDetail: false,
                ...(horizontal ? { yAxisIndex: 0, orient: 'horizontal' } : { xAxisIndex: 0 }),
              },
            ]
          : [],
        series: [series],
      },
      true,
    );
  }
}
