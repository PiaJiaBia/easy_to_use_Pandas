"""Package filtering, schema changes, real training and saved prediction tables."""
import pytest
pw = pytest.importorskip("playwright.sync_api")
from test_files_ui import workspace, open_main, save_name, import_main
from test_ui import until, wait


@pytest.fixture
def page(tmp_path):
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            with workspace(browser, tmp_path / "data") as p:
                yield p
        finally:
            browser.close()


def select(p,key):
    p.locator("#package-select").select_option(key)
    until(p, f"packageKey==='{key}' && !loadingLib && library.length>0")
    assert p.evaluate("library.every(a=>a.api.startsWith(packageKey+'.'))") or key=="pandas"


def recipe(p,key):
    p.locator("#common").click()
    p.locator("#search").fill(p.evaluate(f"catalogRecipes.find(a=>a.id==='{key}').name"))
    p.locator(f'[data-id="{key}"]').click()
    wait(p, f"active.id==='{key}'")


def test_package_selection_preserves_code_and_disambiguates_api(page):
    p=page
    wait(p)
    baseline=p.evaluate("[editor.getValue(),lastResult.previewId,ds.size]")
    for key in ["numpy","scipy","sklearn","pandas"]:
        select(p,key)
        assert p.evaluate("[editor.getValue(),lastResult.previewId,ds.size]")==baseline
        assert p.locator("#active-package").inner_text()=="pandas"
    p.locator("#all").click()
    select(p,"numpy")
    p.locator("#search").fill("np.mean")
    p.locator('[data-api="numpy.mean"]').click()
    wait(p,"active.api==='numpy.mean'")
    assert p.evaluate("lastResult.rows[0][0]")==pytest.approx(4951.388020833333)
    p.locator('#params [data-key=col]').select_option(label="成本")
    wait(p,"latestCode.includes('成本')")
    assert p.evaluate("lastResult.rows[0][0]")<4951
    select(p,"scipy")
    assert p.locator("#active-package").inner_text()=="NumPy"
    assert p.evaluate("editor.getValue().includes('成本')")
    p.locator("#family").select_option("scipy.stats")
    p.locator("#search").fill("sp.stats.zscore")
    p.locator('[data-api="scipy.stats.zscore"]').click()
    wait(p,"active.api==='scipy.stats.zscore'")
    assert p.evaluate("lastResult.total")==1152
    p.locator('#params [data-key=ddof]').select_option("1")
    wait(p,"latestCode.includes('ddof=1')")
    select(p,"sklearn")
    p.locator("#search").fill("scikit-learn.linear_model.LinearRegression")
    p.locator('[data-api="sklearn.linear_model.LinearRegression"]').click()
    wait(p,"lastResult.total===231 && active.api==='sklearn.linear_model.LinearRegression'")
    assert "RMSE" in p.locator("#text").text_content()
    p.locator('#params [data-key=features]').click()
    assert p.locator('#feature-list input:disabled').count()==1
    p.locator("#clear-all").click()
    assert p.locator("#pick-features").is_disabled()
    p.locator('#feature-list label').filter(has_text="成本").click()
    p.locator('#pick-features').click()
    wait(p,"latestCode.includes(\"in ['成本']\")")
    p.locator('#params [data-key=target]').select_option(label="成本")
    wait(p,"latestCode.includes(\"target = '成本'\") && latestCode.includes(\"in ['销售额']\")")
    assert p.locator('#plot canvas').is_visible()
    recipe(p,"ml_logistic")
    assert "准确率" in p.locator("#text").text_content()
    assert p.locator("#images img").first.is_visible()
    select(p,"numpy")
    p.locator("#all").click()
    p.locator("#search").fill("numpy.load")
    p.locator('[data-api="numpy.load"]').click()
    assert p.locator("#notice").is_visible() and p.locator("#live").is_disabled()


def test_same_frame_across_packages_and_saved_model_results(page):
    p=page
    select(p,"numpy")
    rows=[f"{n},{2*n+3}" for n in range(100)]
    raw="自有数据.csv"
    import_main(p,raw,("长度,金额\n"+"\n".join(rows)).encode(),"text/csv")
    wait(p,"ds.size[0]===100 && !loadingLib")
    assert p.locator("#package-select").input_value()=="numpy"
    recipe(p,"np_isfinite")
    p.locator("#apply").click()
    wait(p,"!loadingLib && ds.canUndo")
    select(p,"scipy")
    recipe(p,"sp_pearsonr")
    assert p.evaluate("lastResult.rows[0][1]")==pytest.approx(1)
    select(p,"sklearn")
    recipe(p,"ml_linear")
    assert p.evaluate("lastResult.total")==20
    assert p.evaluate("lastResult.rows.every(r=>Math.abs(r[2])<1e-9)")
    p.locator("#save-result").click()
    save_name(p,"留出集预测")
    p.locator("#ops-toggle").click()
    select(p,"pandas")
    p.locator("#reset").click()
    p.locator("#confirm").click()
    wait(p,"!ds.canUndo")
    open_main(p,"留出集预测",20)
    assert p.evaluate("ds.fields")==["真实值","预测值","残差"]
    recipe(p,"head")
    assert p.evaluate("lastResult.total")==10
