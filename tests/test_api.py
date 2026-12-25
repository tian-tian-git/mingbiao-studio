import base64
import http.client
import json
import threading
import unittest
import urllib.request

from server import MAX_REQUEST_BYTES, create_server
from studio.metadata import scan_metadata
from tests.test_llm_pipeline import minimal_png


class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server("127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def post(self, path, payload, expected=200):
        request = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
        try:
            response = urllib.request.urlopen(request, timeout=10)
            status, body = response.status, response.read()
            headers = response.headers
        except urllib.error.HTTPError as exc:
            status, body, headers = exc.code, exc.read(), exc.headers
        self.assertEqual(status, expected, body[:500])
        return json.loads(body) if "json" in headers.get("Content-Type", "") else body

    def test_health_discloses_mode_not_secret(self):
        with urllib.request.urlopen(self.base + "/api/health") as response:
            data = json.load(response)
        self.assertTrue(data["status"] == "ok")
        self.assertIn(data["key_status"], ["未配置", f"已配置(长度{len(__import__('os').environ.get('OPENCSG_API_KEY', ''))})"])
        self.assertNotIn("api_key", data)
        self.assertEqual(data["vlm_model"], "qwen3.7-plus")

    def test_samples_has_12_public_entries(self):
        with urllib.request.urlopen(self.base + "/api/samples") as response:
            data = json.load(response)
        self.assertEqual(data["count"], 12)
        for item in data["samples"]:
            self.assertTrue({"id", "title", "scenario_desc", "filename"}.issubset(item))
            self.assertNotIn("expected_status", item)

    def test_sample_image_route_returns_real_bytes(self):
        with urllib.request.urlopen(self.base + "/api/samples/sample-01/image") as response:
            body = response.read()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_inspect_sample_ids(self):
        data = self.post("/api/inspect", {"sample_ids": ["sample-01", "sample-02"], "role": "producer"})
        self.assertEqual(len(data["images"]), 2)
        self.assertEqual(data["analysis_mode"], "local_rules")

    def test_inspect_base64_upload(self):
        encoded = base64.b64encode(minimal_png()).decode()
        data = self.post("/api/inspect", {"images": [{"name": "upload.png", "media_type": "image/png", "data_base64": encoded}]})
        self.assertEqual(data["images"][0]["width"], 1080)
        self.assertEqual(data["images"][0]["metadata_label_count"], 0)

    def test_rejects_external_url_ssrf(self):
        data = self.post("/api/inspect", {"images": [{"name": "bad.png", "url": "http://127.0.0.1/private"}]}, 400)
        self.assertIn("不接受外部图片 URL", data["error"])

    def test_rejects_too_many_images(self):
        data = self.post("/api/inspect", {"images": [], "sample_ids": [str(i % 12 + 1) for i in range(31)]}, 413)
        self.assertIn("30", data["error"])

    def test_rejects_oversized_request_before_reading(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.putrequest("POST", "/api/inspect")
        connection.putheader("Content-Length", str(MAX_REQUEST_BYTES + 1))
        connection.endheaders()
        response = connection.getresponse()
        self.assertEqual(response.status, 413)
        response.read(); connection.close()

    def test_html_export_escapes_xss(self):
        report = {"generated_at": "now", "images": [{"file_name": "<script>alert(1)</script>.png", "overall_status": "fail", "issues": [{"title": "<img src=x onerror=alert(1)>", "detail": "bad"}], "remediation_advice": {"steps": ["<svg onload=alert(1)>"]}, "model_calls": []}]}
        body = self.post("/api/export", {"report": report, "format": "html"}).decode()
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertNotIn("<img src=x onerror=alert(1)>", body)
        self.assertIn("&lt;script&gt;", body)

    def test_csv_formula_injection_and_bom(self):
        report = {"images": [{"file_name": "=HYPERLINK(\"bad\")", "issues": [], "visual_check": {}, "remediation_advice": {}, "model_calls": []}]}
        body = self.post("/api/export", {"report": report, "format": "csv"})
        self.assertTrue(body.startswith(b"\xef\xbb\xbf"))
        self.assertIn("'=HYPERLINK", body.decode("utf-8-sig"))

    def test_json_export(self):
        body = self.post("/api/export", {"report": {"images": []}, "format": "json"})
        self.assertEqual(body["images"], [])

    def test_remediate_readback_has_one_label(self):
        encoded = base64.b64encode(minimal_png()).decode()
        result = self.post("/api/remediate", {"name": "a.png", "media_type": "image/png", "data_base64": encoded, "producer": "DEMO", "produce_id": "ID-1", "label": "1", "merge_duplicate": True})
        output = base64.b64decode(result["data_base64"])
        self.assertEqual(len(scan_metadata(output, "image/png")["carriers"]), 1)
        self.assertEqual(result["verification"]["metadata_label_count"], 1)

    def test_static_index_and_security_headers(self):
        with urllib.request.urlopen(self.base + "/") as response:
            body = response.read().decode()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertIn("明标 Studio", body)

    def test_path_traversal_not_served(self):
        try:
            urllib.request.urlopen(self.base + "/%2e%2e/TASK.md")
            self.fail("路径穿越不应成功")
        except urllib.error.HTTPError as exc:
            self.assertIn(exc.code, {403, 404})


if __name__ == "__main__":
    unittest.main()
