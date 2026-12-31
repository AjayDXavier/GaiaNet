"""Studio privacy, photo sanitization, and explicit paired weather fixtures."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch
from fastapi.testclient import TestClient
from PIL import Image

from gaianet.api import create_app
from gaianet.photo import PhotoAssessment, MAX_PHOTO_BYTES, GeminiPhotoClient, PhotoError
from gaianet.settings import Settings
from gaianet.store import Store
from test_evidence import HEADER, QUERY, create_job
from test_spatial import records


class StudioTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.store=Store(self.root/"gaianet.sqlite3")
        self.a=create_job(self.store,records(1,12,78.4321,17.6543),key="a")
        self.b=create_job(self.store,records(1,15,78.4321,17.6543),key="b",
            query={**QUERY,"start_date":"2025-11-03","end_date":"2025-11-04"})
        self.unshared=create_job(self.store,records(1,12,80,18),key="unshared",
            query={**QUERY,"start_date":"2025-11-05","end_date":"2025-11-06"})
        self.power=Mock();self.photo=Mock()
        self.photo.infer.return_value=PhotoAssessment(candidates=[{"common_name":"Example bird","scientific_name":"Example alpha",
             "confidence":"low","visual_basis":"Fixture"}], habitat_notes="Fixture",visual_notes="Fixture")
        self.cfg=Settings(self.root,operator_token="fixture-token",reference_access_enabled=True,
            climate_live_enabled=True,gemini_live_enabled=True,gemini_key="private-test-key",gemini_model="gemini-test-flash")
        self.client=self.enterContext(TestClient(create_app(self.cfg,power_client=self.power,photo_client=self.photo)))
        self.photo_url="/v1/research/photo/identify"
        out=io.BytesIO()
        im=Image.new("RGB",(64,64),"green")
        exif=im.getexif();exif[270]="PRIVATE IMAGE METADATA"
        im.save(out,"JPEG",exif=exif);self.image=out.getvalue()

    def test_shell_same_origin_and_protected_data(self):
        r=self.client.get("/research/studio")
        self.assertEqual(r.status_code,200)
        self.assertIn("studio.js",r.text)
        self.assertIn("script-src 'self'",r.headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'",r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["X-Frame-Options"],"DENY")
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.assertNotIn(self.a,r.text)
        self.assertEqual(self.client.get("/v1/observations/summary").status_code,401)
        summary=self.client.get("/v1/observations/summary",headers=HEADER)
        self.assertEqual(summary.status_code,200)
        self.assertEqual(summary.headers["Cache-Control"],"no-store")
        state=self.client.get("/v1/research/workspace",headers=HEADER).json()
        self.assertTrue(state["capabilities"]["gemini_configured"])
        self.assertNotIn("private-test-key",str(state))

    def test_photo_opt_in_and_metadata_stripping(self):
        r=self.client.post(self.photo_url,headers={**HEADER,"Content-Type":"image/jpeg"},content=self.image)
        self.assertEqual(r.status_code,200,r.text);body=r.json()
        self.assertEqual(body["candidates"][0]["scientific_name"],"Example alpha")
        self.assertFalse(body["stored"])
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.photo.infer.assert_called_once()
        encoded=self.photo.infer.call_args.args[0]
        self.assertNotIn(b"PRIVATE IMAGE METADATA",encoded)
        with Image.open(io.BytesIO(encoded)) as img:
            self.assertFalse(img.getexif())
        self.assertNotIn("private-test-key",r.text)

    def test_photo_invalid_disabled_and_unauthorized(self):
        headers={**HEADER,"Content-Type":"image/jpeg"}
        self.assertEqual(self.client.post(self.photo_url,headers={"Content-Type":"image/jpeg"},content=self.image).status_code,401)
        self.assertEqual(self.client.post(self.photo_url,headers=headers,content=b"not a photo").status_code,422)
        self.assertEqual(self.client.post(self.photo_url,headers={**HEADER,"Content-Type":"image/png"},content=self.image).status_code,422)
        self.assertEqual(self.client.post(self.photo_url,headers=headers,content=b"x"*(MAX_PHOTO_BYTES+1)).status_code,413)
        self.assertEqual(self.client.post(self.photo_url,headers={**HEADER,"Content-Type":"text/plain"},content=b"x").status_code,415)
        with TestClient(create_app(Settings(self.root,operator_token="fixture-token",reference_access_enabled=True),photo_client=self.photo)) as c:
            self.assertEqual(c.post(self.photo_url,headers=headers,content=self.image).status_code,503)
        self.photo.infer.assert_not_called()

    def test_sdk_request_objects_and_error_sanitization(self):
        mock = MagicMock()
        client = mock.return_value.__enter__.return_value
        client.models.generate_content.return_value.text=self.photo.infer.return_value.model_dump_json()
        provider=GeminiPhotoClient("secret-key","gemini-test-flash")
        with patch("google.genai.Client",mock):
            result=provider.infer(b"fixture")
            self.assertEqual(result.candidates[0].scientific_name,"Example alpha")
            options=mock.call_args.kwargs["http_options"]
            self.assertEqual(options.base_url,"https://generativelanguage.googleapis.com")
            self.assertEqual(options.retry_options.attempts,1)
            request=client.models.generate_content.call_args.kwargs
            self.assertEqual(request["model"],"gemini-test-flash")
            self.assertEqual(request["contents"][1].inline_data.data,b"fixture")
            client.models.generate_content.side_effect=RuntimeError("secret-key private details")
            with self.assertRaises(PhotoError) as failure:
                provider.infer(b"fixture")
            self.assertNotIn("secret-key",str(failure.exception))

    def test_weather_compare_complete_only_and_two_calls(self):
        self.power.daily.side_effect=[
            [{"date":"2025-11-01","T2M":24,"RH2M":60,"PRECTOTCORR":1},
             {"date":"2025-11-02","T2M":26,"RH2M":None,"PRECTOTCORR":2}],
            [{"date":"2025-11-03","T2M":28,"RH2M":60,"PRECTOTCORR":0},
             {"date":"2025-11-04","T2M":30,"RH2M":65,"PRECTOTCORR":4}]]
        r=self.client.post("/v1/research/compare/weather",headers=HEADER,json={
            "baseline_job_id":self.a,"followup_job_id":self.b,"west":78,"south":17})
        self.assertEqual(r.status_code,200,r.text)
        p=r.json();self.assertFalse(p["stored"])
        self.assertEqual(p["differences"]["T2M"]["difference"],4)
        self.assertIsNone(p["differences"]["RH2M"]["difference"])
        self.assertEqual(p["differences"]["PRECTOTCORR"]["difference"],1)
        self.assertEqual(self.power.daily.call_count,2)
        self.assertTrue(all(call.args[:2]==(78.5,17.5) for call in self.power.daily.call_args_list))
        self.assertNotIn("78.4321",r.text)

    def test_weather_preflight_blocks_first_call(self):
        base={"baseline_job_id":self.a,"followup_job_id":self.unshared,"west":78,"south":17}
        self.assertEqual(self.client.post("/v1/research/compare/weather",headers=HEADER,json=base).status_code,409)
        self.assertEqual(self.client.post("/v1/research/compare/weather",json=base).status_code,401)
        self.assertEqual(self.client.post("/v1/research/compare/weather",headers=HEADER,json={**base,"west":78.5}).status_code,422)
        self.power.daily.assert_not_called()

if __name__=="__main__":
    unittest.main()
