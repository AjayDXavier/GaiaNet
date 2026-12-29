import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet.climate import PowerClient, URL
from gaianet.settings import Settings
from gaianet.store import Store
from test_evidence import HEADER, create_job, row

def payload():
    return {"header":{"time_standard":"UTC","fill_value":-999},
            "properties":{"parameter":{
                "T2M":{"20251101":24,"20251102":26},
                "RH2M":{"20251101":65,"20251102":-999},
                "PRECTOTCORR":{"20251101":2,"20251102":3}}}}

class ClimateTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.job=create_job(Store(self.path/"gaianet.sqlite3"),
                            [row(i,"Example "+["alpha","beta","gamma"][i%3],str(10+i%3)) for i in range(1,13)])
        self.calls=[]
        self.answer=lambda: httpx.Response(200,json=payload())
        def handler(request):
            self.calls.append(request)
            return self.answer()
        power=PowerClient(httpx.MockTransport(handler),interval=0)
        self.client=self.enterContext(TestClient(create_app(Settings(self.path,operator_token="fixture-token",
            reference_access_enabled=True,climate_live_enabled=True),power_client=power)))
        self.url=f"/v1/research/jobs/{self.job}/climate-context"

    def post(self,body=None,headers=HEADER):
        return self.client.post(self.url,headers=headers,json=body or {"west":78,"south":17})

    def test_request_and_missingness(self):
        r=self.post(); self.assertEqual(r.status_code,200,r.text)
        v=r.json(); self.assertEqual(v["cell"]["center"],[78.5,17.5])
        self.assertEqual(v["summary"]["T2M"]["mean_on_available_days"],25)
        self.assertEqual(v["summary"]["RH2M"]["valid_days"],1)
        self.assertIsNone(v["series"][1]["RH2M"])
        self.assertEqual(v["summary"]["PRECTOTCORR"]["total_mm_complete_period"],5)
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.assertFalse(v["stored"])
        request=self.calls[0];self.assertEqual(str(request.url).split("?")[0],URL)
        self.assertEqual(dict(request.url.params),{"parameters":"T2M,RH2M,PRECTOTCORR","community":"AG",
            "longitude":"78.5","latitude":"17.5","start":"20251101","end":"20251102","format":"JSON","time-standard":"UTC"})
        self.assertNotIn("Authorization",request.headers)
        self.assertNotIn("fixture",str(request.url))

    def test_denied_and_unretained_no_network(self):
        self.assertEqual(self.post(headers={}).status_code,401)
        self.assertEqual(self.post({"west":0,"south":0}).status_code,409)
        self.assertEqual(self.post({"west":78.5,"south":17}).status_code,422)
        self.assertEqual(self.post({"west":78,"south":17,"species":"Example alpha"}).status_code,422)
        with TestClient(create_app(Settings(self.path,operator_token="fixture-token",reference_access_enabled=True))) as c:
            self.assertEqual(c.post(self.url,headers=HEADER,json={"west":78,"south":17}).status_code,503)
        self.assertEqual(self.calls,[])

    def test_missing_precipitation_not_zero(self):
        p=payload();del p["properties"]["parameter"]["PRECTOTCORR"]["20251102"]
        self.answer=lambda:httpx.Response(200,json=p)
        a=self.post().json()["summary"]["PRECTOTCORR"]
        self.assertIsNone(a["total_mm_complete_period"]);self.assertEqual(a["missing_days"],1)

    def test_rejected_or_malformed_upstream(self):
        for status,expected in [(302,502),(429,429),(500,502)]:
            self.answer=lambda:httpx.Response(status,headers={"Location":"https://example.com"})
            self.assertEqual(self.post().status_code,expected)
        p=payload();p["header"]["time_standard"]="LST"
        self.answer=lambda:httpx.Response(200,json=p)
        self.assertEqual(self.post().status_code,502)
        self.assertEqual(len(self.calls),4)

if __name__=="__main__":
    unittest.main()
