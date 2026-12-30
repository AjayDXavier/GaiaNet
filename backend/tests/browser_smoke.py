"""Optional isolated end-to-end check; run with Playwright and Chromium installed."""
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
import uvicorn
from playwright.sync_api import sync_playwright, expect
from gaianet.api import create_app
from gaianet.climate import PowerClient
from gaianet.reference_data import ReferenceStore
from gaianet.settings import Settings
from gaianet.store import Store
from test_climate import payload
from test_coverage import feature,fixture_file,occurrence,polygon
from test_evidence import QUERY, create_job
from test_reference_data import IUCN_MANIFEST,PP_MANIFEST,iucn_fixture


def smoke():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        job=create_job(Store(root/"gaianet.sqlite3"),[occurrence(i,78.45,17.45) for i in range(1,13)])
        refs=ReferenceStore(root/"references.sqlite3")
        refs.import_file(fixture_file(root/"areas.geojson",[feature(1,polygon(78,17,79,18))]),
                         PP_MANIFEST,authorized_storage=True)
        refs.import_file(iucn_fixture(root/"iucn.csv",[
            ["Example alpha","1001","EN","1","true","2025"],
            ["Example beta","1002","LC","1","true","2025"]]),IUCN_MANIFEST,authorized_storage=True)
        iucn=Mock()
        iucn.lookup.side_effect=lambda scientific_name: (
            {"match_status":"matched","assessment":{"category_code":"EN","year_published":2025},
             "scientific_name":scientific_name,"release":"2026-1","citation":"Synthetic assessment fixture"}
            if scientific_name=="Example alpha" else
            {"match_status":"not_found","assessment":None,"scientific_name":scientific_name,
             "release":"2026-1","citation":"Synthetic assessment fixture"})
        power=PowerClient(httpx.MockTransport(lambda r:httpx.Response(200,json=payload())),interval=0)
        cfg=Settings(root,operator_token="browser-fixture",reference_access_enabled=True,
                     reference_live_enabled=True,climate_live_enabled=True,iucn_token="fake-test-token")
        app=create_app(cfg,iucn_client=iucn,power_client=power)
        server=uvicorn.Server(uvicorn.Config(app,log_level="warning"))
        sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(128);port=sock.getsockname()[1]
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.05)
            assert server.started,"Local test server did not start"
            url=f"http://127.0.0.1:{port}/research/atlas"
            with sync_playwright() as p:
                executable=os.environ.get("GAIANET_CHROMIUM")
                browser=p.chromium.launch(executable_path=executable,headless=True,
                    args=["--no-sandbox","--enable-webgl","--use-gl=angle","--use-angle=swiftshader","--enable-unsafe-swiftshader"])
                page=browser.new_page(viewport={"width":1440,"height":1000},accept_downloads=True)
                errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
                page.goto(url+"#candidate=Example+alpha")
                expect(page.locator("#candidate-name")).to_have_value("Example alpha")
                expect(page.locator("#candidate-handoff")).to_be_visible()
                assert "Example" not in page.url
                page.locator("#candidate-search").click()
                expect(page.locator("#candidate-local-status")).to_contain_text("operator token")
                page.locator("#token").fill("browser-fixture")
                # Separate job discovery from global IUCN; no automatic lookup.
                iucn.lookup.assert_not_called()
                page.locator("#candidate-search").click()
                expect(page.locator("#candidate-local-status")).to_contain_text("1 of 1 matching imports")
                iucn.lookup.assert_not_called()
                page.locator("#candidate-iucn").click()
                expect(page.locator("#candidate-iucn-category")).to_have_text("EN")
                page.locator("#candidate-rows button").click()
                expect(page.locator("#total")).to_have_text("12")
                expect(page.locator("#evidence-species")).to_have_value("Example alpha")
                page.locator("#candidate-name").fill("Absent species")
                expect(page.locator("#candidate-iucn-result")).to_be_hidden()
                page.locator("#candidate-search").click()
                expect(page.locator("#candidate-local-status")).to_contain_text("No imported job")
                page.locator("#candidate-iucn").click()
                expect(page.locator("#candidate-iucn-category")).to_have_text("No matched category")
                page.locator("#token").fill("different-token")
                expect(page.locator("#candidate-iucn-result")).to_be_hidden()
                expect(page.locator("#candidate-local-result")).to_be_hidden()
                page.locator("#token").fill("browser-fixture")
                page.locator("#discover-jobs").click()
                expect(page.locator("#workspace-status")).to_contain_text("1 of 1 imported jobs")
                page.locator("#job-picker").select_option(job);page.locator("#load").click()
                expect(page.locator("#total")).to_have_text("12")
                expect(page.locator("#cellcount")).to_have_text("1")
                page.locator("#view-grid").click();expect(page.locator("#map")).to_be_visible()
                if page.locator("#view-globe").is_enabled():
                    page.locator("#view-globe").click();expect(page.locator("#globe")).to_be_visible()
                    print("WebGL globe initialized")
                else:
                    print("WebGL not available; 2D fallback verified")
                page.locator("#rows button").first.click()
                expect(page.locator("#cell-records")).to_have_text("12")
                page.locator("#climate-run").click();expect(page.locator("#climate-temp")).to_contain_text("25")
                expect(page.locator("#climate-rain")).to_have_text("5 mm")
                page.locator("#evidence-species").fill("Example alpha")
                page.locator("#evidence-load").click();expect(page.locator("#evidence-category")).to_have_text("EN")
                page.locator("#coverage-demo").click();expect(page.locator("#coverage-share")).to_have_text("87.5%")
                expect(page.locator("#coverage-mode")).to_contain_text("SYNTHETIC DEMO")
                page.locator("#coverage-refresh").click();expect(page.locator("#coverage-batch option")).to_have_count(2)
                page.locator("#coverage-batch").select_option(index=1);page.locator("#coverage-run").click()
                expect(page.locator("#coverage-matched")).to_have_text("12")
                expect(page.locator("#coverage-mode")).to_contain_text("Authorized snapshot")
                page.locator("#quality-run").click();expect(page.locator("#quality-candidates")).to_have_text("3")
                page.locator("#risk-refresh").click();expect(page.locator("#risk-batch option")).to_have_count(2)
                page.locator("#risk-batch").select_option(index=1);page.locator("#risk-run").click()
                expect(page.locator("#risk-matched")).to_have_text("2")
                expect(page.locator("#risk-threatened")).to_have_text("1")
                page.locator("#report-preview").click();expect(page.locator("#report-text")).to_contain_text("Internal GBIF aggregate")
                with page.expect_download() as d:page.locator("#report-md").click()
                assert d.value.suggested_filename.endswith(".md")
                assert "Archive SHA-256" in Path(d.value.path()).read_text()
                with page.expect_download() as d:page.locator("#report-json").click()
                report=json.loads(Path(d.value.path()).read_text())
                assert report["ingestion"]["imported"]==12 and report["external_evidence"]["iucn"]=="excluded"
                page.locator("#compare-demo").click()
                expect(page.locator("#compare-mode")).to_contain_text("SYNTHETIC DEMO")
                expect(page.locator("#compare-cells")).to_have_text("9")
                page.locator("#compare-metric").select_option("delta_names")
                page.locator("#compare-rows button").first.click()
                expect(page.locator("#compare-selected")).to_contain_text("reported names")
                second=create_job(Store(root/"gaianet.sqlite3"),[occurrence(i,78.45,17.45) for i in range(1,16)],
                                  key="second-fixture",query={**QUERY,"start_date":"2025-11-03","end_date":"2025-11-04"})
                page.locator("#compare-discover").click()
                expect(page.locator("#compare-choices option")).to_have_count(2)
                page.locator("#compare-baseline").fill(job)
                page.locator("#compare-followup").fill(second)
                page.locator("#compare-run").click()
                expect(page.locator("#compare-mode")).to_contain_text("LOCAL GBIF COMPARISON")
                expect(page.locator("#compare-cells")).to_have_text("1")
                expect(page.locator("#compare-delta")).to_have_text("+3")
                expect(page.locator("#compare-rows")).to_contain_text("+3")
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1"),"Mobile page overflow"
                page.locator("#clear-session").click();expect(page.locator("#token")).to_have_value("")
                expect(page.locator("#job")).to_have_value("");expect(page.locator("#total")).to_have_text("—")
                expect(page.locator("#candidate-name")).to_have_value("")
                expect(page.locator("#compare-result")).to_be_hidden()
                assert not errors,errors
                browser.close()
                print("Browser smoke passed (workspace, atlas, weather, IUCN, v0.6 demo and mock local snapshot, risk, reports, mobile, session clear)")
        finally:
            server.should_exit=True;thread.join(timeout=10);sock.close()


if __name__=="__main__":
    smoke()
