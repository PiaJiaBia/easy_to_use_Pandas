"""Exercise the file manager through Chromium, including a real process restart."""

from contextlib import contextmanager
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
import sys

from openpyxl import Workbook
import pytest

pw = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).resolve().parents[1]
RAW = "订单原始表.csv"
CLEAN = "订单去重版"
SUMMARY = "地区合计"


@contextmanager
def workspace(browser, directory):
    # Each session gets a new kernel, port and browser context. Only this test's
    # temporary data directory survives the restart.
    server = subprocess.Popen(
        [sys.executable, "-B", "panel/server.py", "--no-window"],
        env={**os.environ, "PANDALAB_DATA_DIR": str(directory)},
        cwd=ROOT,
        stdout=subprocess.PIPE,
    )
    errors, downloads = [], []
    try:
        url = server.stdout.readline().decode().strip()
        with browser.new_page(viewport={"width": 1280, "height": 720}) as page:
            page.set_default_timeout(10000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("download", lambda download: downloads.append(download.suggested_filename))
            page.goto(url)
            page.locator("#boot").wait_for(state="hidden")
            page.locator("#status .timing").wait_for()
            yield page
        assert errors == []
        assert downloads == []
    finally:
        server.terminate()
        server.wait(timeout=10)


def files(page):
    if not page.locator("#files-pane").is_visible():
        page.locator("#files-toggle").click()
    pw.expect(page.locator("#files-pane")).to_be_visible()


def entry(page, name):
    return page.locator("#file-list .file-entry").filter(
        has=page.locator("button.open-file").filter(has_text=name)
    )


def more(page, name, action):
    files(page)
    entry(page, name).locator("button.file-more").click()
    page.locator("#content").get_by_role("button", name=action, exact=True).click()


def open_main(page, name, count):
    files(page)
    entry(page, name).locator("button.open-file").click()
    pw.expect(page.locator("#files-pane")).to_be_hidden()
    pw.expect(page.locator("#filename")).to_have_text(name)
    pw.expect(page.locator("#status")).to_have_text(re.compile(rf"^\s*{count:,} 行"))
    assert page.evaluate("ds.size[0]") == count


def save_name(page, name):
    page.locator("#save-name").fill(name)
    page.locator("#save-confirm").click()
    pw.expect(page.locator("#dialog")).to_be_hidden()
    pw.expect(entry(page, name)).to_be_visible()


def import_main(page, filename, data, content_type):
    page.locator("#import").click()
    with page.expect_file_chooser() as chooser:
        page.locator("#pick").click()
    chooser.value.set_files({"name": filename, "mimeType": content_type, "buffer": data})
    pw.expect(page.locator("#filename")).to_have_text(filename)


def test_clean_save_reopen_and_manage(browser_data):
    browser, directory = browser_data
    with workspace(browser, directory) as page:
        # 2,002 distinct rows exceed both the 100-row page and 2,000-row chart.
        # A duplicate near the beginning leaves a detectable gap in the index.
        rows = [f"{'甲' if n % 2 else '乙'},{n}" for n in range(1, 2003)]
        csv = "\n".join(["地区,金额", rows[0], *rows]) + "\n"
        import_main(page, RAW, csv.encode(), "text/csv")
        pw.expect(page.locator("#status")).to_contain_text("2,003 行")
        files(page)
        pw.expect(entry(page, RAW)).to_be_visible()
        page.locator("#ops-toggle").click()
        page.locator("#search").fill("删除重复行")
        page.locator('[data-id="dedup"]').click()
        pw.expect(page.locator("#status")).to_contain_text("2,002 行")
        assert page.evaluate("lastResult.index.slice(0, 3)") == [0, 2, 3]

        # Save the preview directly, without applying it to the raw working df.
        page.locator("#save-result").click()
        save_name(page, CLEAN)
        assert page.evaluate("[ds.name, ds.size[0], lastResult.total, ds.canUndo]") == [
            RAW, 2003, 2002, False
        ]
        open_main(page, CLEAN, 2002)
        assert page.evaluate("lastResult.index.slice(0, 3)") == [0, 2, 3]
        open_main(page, RAW, 2003)
        assert page.evaluate("lastResult.rows.slice(0, 2)") == [["甲", 1], ["甲", 1]]
        open_main(page, CLEAN, 2002)
        page.locator("#search").fill("分组求和")
        page.locator('[data-id="group_sum"]').click()
        pw.expect(page.locator("#status")).to_have_text(re.compile(r"^\s*2 行 × 2 列"))
        assert page.evaluate("lastResult.rows") == [["乙", 1003002], ["甲", 1002001]]
        page.locator("#save-result").click()
        save_name(page, SUMMARY)

    with workspace(browser, directory) as page:
        files(page)
        for name in (RAW, CLEAN, SUMMARY):
            pw.expect(entry(page, name)).to_be_visible()
        page.locator("#file-search").fill("去重")
        pw.expect(entry(page, CLEAN)).to_be_visible()
        pw.expect(entry(page, RAW)).not_to_be_visible()
        page.locator("#file-search").fill("")
        open_main(page, CLEAN, 2002)
        assert page.evaluate("lastResult.index.slice(0, 3)") == [0, 2, 3]
        more(page, SUMMARY, "设为副表")
        pw.expect(page.locator("#dataset")).to_have_attribute("title", re.compile(SUMMARY))
        page.locator("#dataset").click()
        page.locator("#sources").get_by_text("预览副表").click()
        pw.expect(page.locator("#status")).to_have_text(re.compile(r"^\s*2 行 × 2 列"))
        assert page.evaluate("lastResult.rows") == [["乙", 1003002], ["甲", 1002001]]
        page.locator("#dataset").click()
        page.locator("#sources").get_by_text("移除副表").click()
        pw.expect(page.locator("#status")).to_contain_text("2,002 行")
        more(page, SUMMARY, "重命名")
        save_name(page, "旧汇总")
        pw.expect(entry(page, SUMMARY)).to_have_count(0)
        more(page, "旧汇总", "删除")
        page.locator("#confirm").click()
        pw.expect(entry(page, "旧汇总")).to_have_count(0)
        open_main(page, RAW, 2003)
        open_main(page, CLEAN, 2002)


def test_save_and_open_without_overwriting_a_name(browser_data):
    browser, directory = browser_data
    with workspace(browser, directory) as page:
        import_main(page, RAW, "地区,金额\n甲,13\n甲,13\n乙,7\n".encode(), "text/csv")
        pw.expect(page.locator("#status")).to_contain_text("3 行")
        page.locator("#search").fill("删除重复行")
        page.locator('[data-id="dedup"]').click()
        pw.expect(page.locator("#status")).to_contain_text("2 行")
        page.locator("#save-result").click()
        page.locator("#save-name").fill(RAW)
        page.locator("#save-open").click()
        pw.expect(page.locator("#file-error")).to_contain_text("同名")
        page.locator("#save-name").fill(CLEAN)
        page.locator("#save-open").click()
        pw.expect(page.locator("#filename")).to_have_text(CLEAN)
        pw.expect(page.locator("#status")).to_contain_text("2 行")
        assert page.evaluate("ds.size[0]") == 2
        assert page.evaluate("ds.files.length") == 2
        assert page.evaluate("ds.files[0].parent===ds.files[1].id")
        page.locator("#search").fill("分组求和")
        page.locator('[data-id="group_sum"]').click()
        pw.expect(page.locator("#operation")).to_have_text("分组求和")
        pw.expect(page.locator("#status .timing")).to_be_visible()
        assert page.evaluate("lastResult.rows") == [["甲", 13], ["乙", 7]]
        open_main(page, RAW, 3)
        assert page.evaluate("lastResult.rows[1]") == ["甲", 13]


def test_workbook_sheets_and_applied_result(browser_data):
    browser, directory = browser_data
    name = "销售台账.xlsx"
    workbook = Workbook()
    workbook.active.title = "春季"
    workbook.active.append(["金额"])
    workbook.active.append([100])
    summer = workbook.create_sheet("夏季")
    summer.append(["金额"])
    summer.append([81])
    summer.append([93])
    data = BytesIO()
    workbook.save(data)
    workbook.close()

    with workspace(browser, directory) as page:
        import_main(
            page, name, data.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        files(page)
        pw.expect(entry(page, name)).to_be_visible()

    with workspace(browser, directory) as page:
        open_main(page, name, 1)
        page.locator("#dataset").click()
        page.locator("#sources").get_by_text("夏季", exact=True).click()
        pw.expect(page.locator("#status")).to_have_text(re.compile(r"^\s*2 行 × 1 列"))
        assert page.evaluate("lastResult.rows") == [[81], [93]]

        # A pending edit must not silently save the previous sheet's preview.
        page.locator("label.toggle").filter(has=page.locator("#live")).click()
        page.locator(".CodeMirror").click()
        page.keyboard.press("Control+a")
        page.keyboard.type("result = df.head(1)")
        pw.expect(page.locator("#save-result")).to_be_disabled()
        page.locator("#run").click()
        pw.expect(page.locator("#status")).to_have_text(re.compile(r"^\s*1 行 × 1 列"))
        page.locator("#apply").click()
        pw.expect(page.locator("#undo")).to_be_enabled()
        page.keyboard.press("Control+s")
        save_name(page, "夏季首笔")

    with workspace(browser, directory) as page:
        open_main(page, "夏季首笔", 1)
        assert page.evaluate("lastResult.rows") == [[81]]
        open_main(page, name, 1)
        assert page.evaluate("lastResult.rows") == [[100]]
        more(page, name, "重命名")
        save_name(page, "原始台账")
        pw.expect(entry(page, name)).to_have_count(0)
        open_main(page, "夏季首笔", 1)
        open_main(page, "原始台账", 1)
        page.locator("#dataset").click()
        page.locator("#sources").get_by_text("夏季", exact=True).click()
        pw.expect(page.locator("#status")).to_have_text(re.compile(r"^\s*2 行 × 1 列"))
        assert page.evaluate("lastResult.rows") == [[81], [93]]
        files(page)
        pw.expect(page.locator("#file-list .file-entry")).to_have_count(2)


@pytest.fixture
def browser_data(tmp_path):
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            yield browser, tmp_path / "files"
        finally:
            browser.close()
