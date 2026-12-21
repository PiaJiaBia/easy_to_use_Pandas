"""Browser integration tests. Run with pytest, Playwright and its Chromium binary."""
from pathlib import Path
import csv
import io
import os
import time
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

pw = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    server = subprocess.Popen(
        [sys.executable, "-B", "panel/server.py", "--no-window"],
        cwd=ROOT, stdout=subprocess.PIPE,
        env={**os.environ, "DATALAB_DATA_DIR": str(tmp_path_factory.mktemp("files"))},
    )
    try:
        url = server.stdout.readline().decode().strip()
        with pw.sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            yield url, browser
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


@pytest.fixture()
def page(app):
    url, browser = app
    p = browser.new_page(viewport={"width": 1280, "height": 720})
    errors = []
    p.set_default_timeout(8500)
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.goto(url)
    until(p,"valid && library.length > 4000")
    p.locator("#dataset").click()
    p.locator("#sources").get_by_text("载入示例数据", exact=True).click()
    if p.locator("#confirm").is_visible():
        p.locator("#confirm").click()
    wait(p, "lastResult.total === 8 && ds.name==='销售明细.csv'")
    yield p
    p.close()
    assert not errors


def until(p, condition):
    # Avoid wait_for_function's eval() under the app's strict CSP.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if p.evaluate(condition):
            return
        p.wait_for_timeout(60)
    raise AssertionError((condition, p.locator("#status").inner_text(), p.locator("#notice").inner_text(),
                          p.evaluate("editor.getValue()")))


def wait(p, condition="true"):
    until(p, "valid && !busy && !changing && (" + condition + ")")


def test_server_rejects_unauthorized_requests(app):
    url, _ = app
    root, token = url.split("#")
    for bad in [{"Origin": root.rstrip("/")}, {"Origin": "https://example.invalid", "X-PandaLab": token},
                {"X-PandaLab": token}, {"Host": "example.invalid", "Origin": root.rstrip("/"), "X-PandaLab": token}]:
        req = urllib.request.Request(root + "api/ping", data=b"{}", headers=bad)
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 403


def test_datalab_identity(page):
    assert page.title() == "DataLab · 数据分析工作台"
    assert page.locator(".brand").inner_text() == "DataLab"
    assert "DataLab" in page.locator("#boot b").text_content()
    for selector in (".brand img", "#boot img"):
        logo = page.locator(selector)
        assert logo.get_attribute("src") == "/static/datalab.svg"
        assert logo.evaluate("img => img.complete && img.naturalWidth > 0")
    icons = page.locator("link[rel=icon]").evaluate_all("links => links.map(link => link.href)")
    assert {url.rsplit("/", 1)[-1] for url in icons} == {"datalab.svg", "datalab.ico"}
    for url in icons:
        response = page.request.get(url)
        assert response.ok and response.headers["content-type"].startswith("image/")
    page.locator("#help").click()
    assert page.locator("#dialoghead h2").inner_text() == "使用 DataLab"
    page.locator("#close").click()


def test_controls_graph_table_and_history(page):
    p = page
    assert p.locator("#plot canvas").bounding_box()["height"] > 180
    assert p.locator(".grid tbody tr").count() == 8
    assert p.locator("tbody tr").first.locator("td").all_text_contents() == ["0", "华东", "1213509"]
    p.locator("#params [data-key=by]").select_option(label="渠道")
    wait(p, "lastResult.total === 3")
    p.locator("#params [data-key=col]").select_option(label="成本")
    wait(p, "lastResult.columns[1].name==='成本'")
    assert p.evaluate("editor.getValue().split('成本').length") == 3
    p.locator("#params [data-key=col]").select_option(label="订单量")
    wait(p, "lastResult.columns[1].name==='订单量'")
    p.locator("#params [data-key=asc]").select_option(label="升序")
    wait(p, "lastResult.rows[0][1] < lastResult.rows[1][1]")
    assert p.evaluate("chart.plot.getOption().series[0].data") == p.evaluate("lastResult.rows.map(x=>x[1])")
    for name in ["折线图", "面积图", "散点图", "环形图", "直方图", "条形图", "柱状图"]:
        p.locator("#type").click()
        p.locator("#types").get_by_text(name,exact=True).click()
        assert p.locator("#type").inner_text() == name
    with p.expect_download() as saved:
        p.locator("#savechart").click()
    assert saved.value.path().read_bytes().startswith(b"\x89PNG")
    p.locator("[data-tab=table]").click()
    assert p.locator("#table").is_visible()
    p.locator("#apply").click()
    wait(p, "ds.size[0]===3 && ds.canUndo")
    p.locator("#undo").click()
    wait(p, "ds.size[0]===1152 && !ds.canUndo && lastResult.total===1152")
    p.locator("#next").click()
    until(p,"document.querySelector('.pager').innerText.includes('2 / 12')")
    p.locator("#history").click()
    assert p.locator(".history").count() >= 4
    p.locator(".load").last.click()
    p.locator("#run").click()
    wait(p, "lastResult.total===8")


def test_search_edit_and_recover(page):
    p=page
    p.locator("#all").click()
    p.locator("#search").fill("DataFrame.head")
    p.locator('[data-id="api_DataFrame_head"]').click()
    wait(p, "lastResult.total===5")
    p.locator('#params input').fill("13")
    wait(p, "lastResult.total===13")
    p.locator(".CodeMirror").click()
    p.keyboard.press("Control+a")
    p.keyboard.type("result = df.tail(7)")
    wait(p, "lastResult.total===7")
    assert p.evaluate("lastResult.index[0]") == 1145
    p.locator(".toggle").first.click()
    p.keyboard.press("Control+Enter")
    wait(p)
    p.locator(".CodeMirror").click()
    p.keyboard.press("Control+a")
    p.keyboard.type("result = df[")
    p.keyboard.press("Control+Enter")
    p.locator("#notice .error").wait_for()
    assert "SyntaxError" in p.locator("#notice").inner_text()
    p.locator("#restore").click()
    wait(p, "lastResult.total===5")
    p.locator("#search").fill("DataFrame.to_excel")
    p.locator('[data-id="api_DataFrame_to_excel"]').click()
    assert p.locator("#live").is_disabled()
    assert p.locator("#notice").is_visible()
    assert p.locator("#apply").is_disabled()
    p.locator("#search").fill("DataFrame.plot.bar")
    p.locator('[data-id="api_DataFrame_plot_bar"]').click()
    p.locator("#images img").first.wait_for()
    assert p.locator("#images img").first.evaluate("el=>el.src.startsWith('data:image/png;base64,')")


def test_import_export_and_cancel(page):
    p=page
    p.locator("#import").click()
    with p.expect_file_chooser() as chooser:
        p.locator("#pick").click()
    csv_data='店名,金额\n北京,20\n上海,10\n北京,40\n<img src=x>,1\n'
    chooser.value.set_files({"name":"示例.csv","mimeType":"text/csv","buffer":csv_data.encode()})
    wait(p,"ds.name==='示例.csv' && lastResult.total===4")
    assert not p.locator("#table img").count()
    p.locator("#search").fill("分组求和")
    p.locator('[data-id="group_sum"]').click()
    wait(p,"lastResult.rows[0][1]===60")
    p.locator("#export").click()
    with p.expect_download() as saved:
        p.locator("#formats").get_by_text("CSV 文件").click()
    exported=saved.value.path().read_text(encoding="utf-8-sig")
    assert list(csv.reader(io.StringIO(exported)))[1]==["北京","60"]
    p.locator("#apply").click()
    wait(p,"ds.canUndo && ds.size[0]===3")
    p.evaluate("editor.setValue('import time\\ntime.sleep(30)')")
    until(p,"busy")
    p.locator("#run").click()
    p.locator("#notice .error").wait_for()
    p.locator("#restore").click()
    wait(p,"lastResult.rows[0][1]===60 && lastResult.total===3")
    p.locator("#undo").click()
    wait(p,"lastResult.total===4")
