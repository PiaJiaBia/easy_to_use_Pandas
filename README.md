# PandaLab · easy_to_use_Pandas

在中文操作面板里使用真实的 pandas。点击左侧操作，右侧会生成可以修改的 Python 代码。改动参数后，图表和数据表自动更新。

![PandaLab 分组求和示例](docs/workspace.png)

## 启动

在已安装依赖的 Windows 电脑上，双击 **启动 PandaLab.cmd**。应用优先打开独立的 Edge 窗口。没有 Edge 时使用默认浏览器。请保留同一目录下的 `panel` 文件夹。

新电脑建议使用 Python 3.12 至 3.14。进入仓库根目录后，在 Windows PowerShell 中执行以下命令安装依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe panel\server.py
```

macOS 和 Linux 可以用以下命令启动。如图像中的中文显示不全，请安装 Noto Sans CJK SC 字体。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python panel/server.py
```

前端资源随仓库分发，不需要 Node.js 或在线 CDN。测试环境为 Windows、Python 3.14 和 pandas 3.0.3。

## 第一次使用

1. 应用自带 1,152 行模拟销售明细。默认按地区汇总销售额。将「分组列」换成「渠道」，会看到 8 根柱变成 3 根。
2. 把「数值列」改为「成本」，或直接修改编辑器里的 `.sum()`，换成 `.mean()`。关闭「实时运行」后可用 Ctrl + Enter 手动执行。
3. 在「可视化」中选择柱状图、折线图、面积图、环形图、散点图、直方图或条形图。可换坐标轴、设置颜色、下载 PNG，或切到「数据表」查看逐行结果。Python 自行绘制的 Matplotlib 图像也会显示在这里。
4. 每次预览从当前工作表的副本开始。「应用结果」将当前表格结果设为新的主表，可继续下一项操作。可以撤销最近 20 步，或还原到导入时的主表。运行记录保留当前窗口最近 60 次代码记录。
5. 通过「导出结果」保存完整 CSV、TSV、Excel、JSON、Parquet 或当前代码。代码文件不包含数据，复用时请先定义 `df` 和所需的 `df2`。

## 操作面板覆盖范围

- **常用操作**按数据查看、筛选排序、数据清洗、列与索引、数值计算、统计分析、分组聚合、合并拼接、透视重塑、时间序列、文本处理和窗口计算分类。可用按钮与参数随数据变化，示例数据提供 141 项，加入副表后为 142 项。
- **全部 API** 从本机 pandas 读取公开接口，按对象分组，可按功能筛选。按 `/` 搜索，例如 `DataFrame.pivot_table`、`Series.str.contains`、`pd.read_csv`。点操作标题旁的信息图标查看说明和签名。目录条目包括函数、类、方法、属性、别名、选项和继承成员。
- pandas 3.0.3 下，目录涵盖 179 组、4,706 个条目。其中 4,368 个默认示例已在内置数据上逐项执行，并通过结果转换和序列化测试。其余 338 条带铅笔图标，点击生成代码，需检查后手动运行。外部文件、数据库、注册操作、可选依赖等需要实际路径、参数或环境。某些继承接口在对应类型上并未实现，模板会说明限制。
- 目录中的示例会按列类型匹配数据。日期偏移量、特殊索引、稀疏数组等示例可能在代码中构造专用数据。新数据上的运行结果取决于列类型、缺失值、索引和所选参数。任意 pandas 表达式都可以直接写在编辑器中。

## 数据与代码

选择「导入数据」或把文件拖入窗口。支持 CSV、TSV、TXT、XLSX、XLSM、JSON、JSON Lines、Parquet、Feather 和 ORC。可从顶部文件菜单切换主表的 Excel 工作表。关联时再导入一份副表，副表默认读取首张工作表。

| 名称 | 内容 |
| --- | --- |
| `df` / `df2` | 主表 / 副表。未导入副表时 `df2` 为 `None` |
| `pd` / `np` / `plt` | pandas / NumPy / matplotlib.pyplot |
| `result` | 自定义输出。优先显示最后一行非空表达式的值，随后取 `result`，最后取修改后的 `df` |

例如，基于内置数据在「自定义代码」里计算不同渠道的月度毛利，再切换到「可视化」选择坐标轴。

```python
result = (
    df.assign(月份=df["日期"].dt.strftime("%Y-%m"), 毛利=df["销售额"] - df["成本"])
      .pivot_table(index="月份", columns="渠道", values="毛利", aggfunc="sum")
      .reset_index()
)
```

按 Ctrl + Space 补全代码，拖动中间分隔线调整面板高度。可在「输出」查看打印内容和警告。表格每页 100 行，图表取前 2,000 行以内且限制约 10 万个单元格，预览单元格超过 4,096 个字符时截断。导出使用完整结果并保留自定义索引。单次文件上传限 256 MB。大表的工作副本、结果和撤销快照都占用内存。

## 本地运行与信任边界

- 服务只监听本机回环地址，使用随机端口和会话凭据。无需把数据交给远程服务器。请不要分享终端打印的带凭据启动地址。关闭页面约五分钟后服务自动退出。会话数据保存在内存中，退出前请导出需要保留的内容。
- 编辑器和表达式参数使用当前用户的 Python 权限，能访问本地文件和网络。请只运行可信代码，只读取可信文件。粘贴代码会暂停自动执行。带外部操作的 API 模板默认手动执行。
- 点击「停止」可终止计算并在下次运行时恢复上次应用的工作数据。撤销或停止不能回滚自行执行的文件写入、数据库操作或外部请求。路径相对于本项目根目录解析。

## 验证与开发

在激活的 Python 环境中安装测试依赖后运行以下命令。

```sh
python -m pip install pytest playwright
python -m playwright install chromium
python -m pytest -q
```

`tests/test_library.py` 对照 pandas 的公开名称、类型成员和访问器检查覆盖范围，运行所有自动模板。`test_catalog.py` 验证不同数据类型的常用按钮。`test_engine.py` 验证数据导入、运行、绘图、撤销和导出。`test_ui.py` 使用 Chromium 测试真实窗口交互和本地请求校验。未安装 Playwright 时跳过浏览器测试。

前端依赖包括 CodeMirror 5.65.21、Apache ECharts 6.1.0 和 Lucide 0.539.0。随附的许可与声明位于 [panel/static/vendor](panel/static/vendor)。
