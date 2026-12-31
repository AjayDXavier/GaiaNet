"""Local Chromium end-to-end for React Studio; all provider results are fixtures."""
import io
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import uvicorn
from PIL import Image
from playwright.sync_api import sync_playwright, expect
from gaianet.api import create_app
from gaianet.photo import PhotoAssessment
from gaianet.settings import Settings
from gaianet.store import Store
from gaianet.reference_data import ReferenceStore
from test_evidence import QUERY, create_job
from test_spatial import records
from test_reference_data import IUCN_MANIFEST, iucn_fixture


def smoke():
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory);store=Store(root/"gaianet.sqlite3")
        first=create_job(store,records(1,12,78.45,17.45),key="baseline")
        second=create_job(store,records(1,18,78.45,17.45),key="followup",
            query={**QUERY,"start_date":"2025-11-03","end_date":"2025-11-04"})
        refs=ReferenceStore(root/"references.sqlite3")
        refs.import_file(iucn_fixture(root/"iucn.csv",[["Example alpha","1001","EN","1","true","2025"]]),
                         IUCN_MANIFEST,authorized_storage=True)
        iucn=Mock();iucn.lookup.return_value={"scientific_name":"Example alpha","match_status":"matched",
            "assessment":{"category_code":"EN"},"release":"2026-1","citation":"Synthetic fixture","interpretation":"Global fixture only"}
        power=Mock();power.daily.side_effect=lambda lon,lat,start,end:[
            {"date":start.isoformat(),"T2M":25,"RH2M":65,"PRECTOTCORR":2},
            {"date":end.isoformat(),"T2M":27,"RH2M":70,"PRECTOTCORR":3}]
        photo=Mock();photo.infer.return_value=PhotoAssessment(candidates=[{
            "common_name":"Example bird","scientific_name":"Example alpha","confidence":"low","visual_basis":"Fictional model fixture"}],
            habitat_notes="Fixture",visual_notes="Fixture")
        cfg=Settings(root,operator_token="studio-fixture",reference_access_enabled=True,
            reference_live_enabled=True,iucn_token="fake",climate_live_enabled=True,
            gemini_live_enabled=True,gemini_key="fake",gemini_model="gemini-test-flash")
        app=create_app(cfg,iucn_client=iucn,power_client=power,photo_client=photo)
        server=uvicorn.Server(uvicorn.Config(app,log_level="warning"))
        sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(128);port=sock.getsockname()[1]
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            for _ in range(200):
                if server.started:break
                time.sleep(.05)
            assert server.started
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=os.environ.get("GAIANET_CHROMIUM"),headless=True,
                     args=["--no-sandbox","--enable-webgl","--use-gl=angle","--use-angle=swiftshader","--enable-unsafe-swiftshader"])
                page=browser.new_page(viewport={"width":1440,"height":1000},accept_downloads=True)
                errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{port}/research/studio")
                expect(page.get_by_role("heading",name="Connect local workspace")).to_be_visible()
                page.get_by_label("Operator token").fill("wrong")
                page.get_by_role("button",name="Connect",exact=True).click()
                expect(page.get_by_role("alert")).to_contain_text("authorization")
                page.get_by_label("Operator token").fill("studio-fixture")
                page.get_by_role("button",name="Connect",exact=True).click()
                expect(page.get_by_role("heading",name="Biodiversity intelligence")).to_be_visible()
                iucn.lookup.assert_not_called();photo.infer.assert_not_called();power.daily.assert_not_called()
                if os.environ.get("GAIANET_SCREENSHOT"):page.screenshot(path=os.environ["GAIANET_SCREENSHOT"],full_page=True)
                page.get_by_label("Imported job",exact=True).select_option(first)
                page.get_by_role("button",name="Observation atlas",exact=True).click()
                page.get_by_role("button",name="Load observation grid").click()
                expect(page.get_by_text("Retained cells",exact=True)).to_be_visible()
                page.get_by_role("button",name="78:17").click()
                page.get_by_role("button",name="Request weather").click()
                expect(page.get_by_text("Mean temperature (available days)",exact=True)).to_be_visible()
                page.get_by_role("button",name="Review quality").click()
                expect(page.get_by_text("Records without name")).to_be_visible()
                page.get_by_role("button",name="Species identification",exact=True).click()
                image=io.BytesIO();Image.new("RGB",(32,32),"green").save(image,"PNG")
                page.locator('input[type="file"]').set_input_files({"name":"fixture.png","mimeType":"image/png","buffer":image.getvalue()})
                page.get_by_role("button",name="Identify with Gemini").click()
                expect(page.get_by_text("Example bird",exact=True)).to_be_visible()
                page.get_by_role("button",name="Research this name").click()
                page.get_by_role("button",name="Find matching imports").click()
                expect(page.get_by_text("candidate",exact=True)).to_have_count(2)
                page.get_by_role("button",name="Lookup global IUCN").click()
                expect(page.get_by_text("EN",exact=True)).to_be_visible()
                page.get_by_role("button",name="Temporal & weather",exact=True).click()
                page.get_by_role("button",name="Try synthetic demo").click()
                expect(page.get_by_text("SYNTHETIC DEMO · Fictional data, not real biodiversity evidence")).to_be_visible()
                page.get_by_label("Earlier window").select_option(first)
                page.get_by_label("Later window").select_option(second)
                page.get_by_role("button",name="Compare imports").click()
                expect(page.get_by_text("Local GBIF comparison",exact=False)).to_be_visible()
                page.get_by_role("button",name="78:17").click()
                page.get_by_role("button",name="Compare weather windows").click()
                expect(page.get_by_text("Mean temperature Δ")).to_be_visible()
                page.get_by_role("button",name="Conservation",exact=True).click()
                page.get_by_role("button",name="Load snapshots").click()
                page.get_by_label("IUCN snapshot").select_option(index=1)
                page.get_by_role("button",name="Screen reported names").click()
                expect(page.get_by_text("CR / EN / VU candidates")).to_be_visible()
                page.get_by_role("button",name="Try synthetic boundaries").click()
                expect(page.get_by_role("heading",name="SYNTHETIC DEMO")).to_be_visible()
                page.get_by_role("button",name="GBIF imports",exact=True).click()
                page.get_by_role("button",name="Preview request").click()
                expect(page.get_by_role("button",name="Submit GBIF download")).to_be_disabled()
                page.get_by_role("button",name="Research reports",exact=True).click()
                page.get_by_role("button",name="Generate report").click()
                expect(page.locator("pre.report")).to_contain_text("Internal GBIF aggregate")
                with page.expect_download() as d:page.get_by_role("button",name="Download JSON report").click()
                assert d.value.suggested_filename.endswith(".json")
                with page.expect_download() as d:page.get_by_role("button",name="Download Markdown").click()
                assert d.value.suggested_filename.endswith(".md")
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"),"Mobile layout overflow"
                page.get_by_role("button",name="Clear session").click()
                expect(page.get_by_label("Operator token")).to_have_value("")
                assert page.evaluate("localStorage.length === 0 && sessionStorage.length === 0")
                assert not errors,errors
                browser.close()
                print("React Studio browser smoke passed: login, grid, weather, photo candidates, IUCN, compare and paired weather, conservation, preview, reports, mobile, clear.")
        finally:
            server.should_exit=True;thread.join(timeout=10);sock.close()

if __name__=="__main__":
    smoke()
