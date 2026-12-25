import base64
import json
import os
import struct
import unittest
import zlib
from unittest.mock import patch

from studio.llm_client import LLMError, OpenCSGClient, extract_json
from studio.pipeline import inspect_batch, inspect_image


def minimal_png():
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1080, 1080, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00" + b"\x00" * 1080 * 3)) + chunk(b"IEND", b"")


def success_body(text=None, prompt=100, completion=20):
    return {"choices": [{"message": {"content": text or json.dumps({"present": True, "visible_label_text": "AI生成", "bbox": [800, 900, 1000, 960]})}}], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}, "id": "resp-safe"}


class LLMTests(unittest.TestCase):
    def test_success_cost_and_log(self):
        calls = []
        def transport(url, headers, payload, timeout):
            calls.append((url, headers, payload, timeout))
            return 200, {"x-request-id": "req-safe"}, success_body()
        client = OpenCSGClient("sk-test-secret-key-123456", transport=transport)
        result = client.inspect_visual(base64.b64encode(minimal_png()).decode(), "image/png", 1080, 1080)
        self.assertEqual(calls[0][1]["Authorization"], "Bearer sk-test-secret-key-123456")
        self.assertEqual(result["call_log"]["request_id"], "req-safe")
        self.assertAlmostEqual(result["call_log"]["cost_cny"], 100 * 4.4 / 1e6 + 20 * 17.6 / 1e6)
        self.assertNotIn("sk-test", json.dumps(result))

    def test_429_retries_then_succeeds(self):
        attempts = []
        sleeps = []
        def transport(*args):
            attempts.append(1)
            return (429, {}, {"error": {"message": "busy"}}) if len(attempts) < 3 else (200, {}, success_body())
        client = OpenCSGClient("secret", transport=transport, sleep=sleeps.append)
        client.generate_advice("a.png", [], "AI生成")
        self.assertEqual(len(attempts), 3)
        self.assertEqual(len(sleeps), 2)

    def test_401_does_not_retry(self):
        attempts = []
        def transport(*args):
            attempts.append(1)
            return 401, {}, {"error": {"message": "unauthorized"}}
        client = OpenCSGClient("bad", transport=transport)
        with self.assertRaises(LLMError):
            client.generate_advice("a.png", [], "AI生成")
        self.assertEqual(len(attempts), 1)

    def test_missing_usage_estimates_tokens(self):
        body = success_body()
        del body["usage"]
        client = OpenCSGClient("secret", transport=lambda *args: (200, {}, body))
        result = client.generate_advice("a.png", [], "AI生成")
        self.assertGreater(result["call_log"]["prompt_tokens"], 0)
        self.assertGreater(result["call_log"]["completion_tokens"], 0)

    def test_extract_json_from_fence(self):
        self.assertEqual(extract_json('```json\n{"present": false}\n```'), {"present": False})

    def test_pipeline_auth_failure_degrades_and_hides_key(self):
        secret = "sk-test-secret-key-123456"
        client = OpenCSGClient(secret, transport=lambda *args: (401, {}, {"error": {"message": "bad key"}}))
        result = inspect_image("demo.png", minimal_png(), use_vlm=True, use_llm_advice=True, client=client)
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(secret, serialized)
        self.assertEqual(result["analysis_mode"], "local_rules")
        self.assertEqual(result["model_calls"], [])
        self.assertIn("OPENCSG-VLM-FALLBACK", {i["rule_id"] for i in result["issues"]})

    def test_pipeline_live_mode_and_visual_geometry(self):
        client = OpenCSGClient("secret", transport=lambda *args: (200, {}, success_body()))
        result = inspect_image("demo.png", minimal_png(), use_vlm=True, client=client)
        self.assertEqual(result["analysis_mode"], "live_opencsg")
        self.assertEqual(result["visual_check"]["font_height_px"], 60)
        self.assertEqual(len(result["model_calls"]), 1)

    def test_budget_stops_remaining_model_calls(self):
        attempts = []
        def transport(*args):
            attempts.append(1)
            return 200, {}, success_body(prompt=1000000, completion=1000000)
        client = OpenCSGClient("secret", transport=transport)
        with patch.dict(os.environ, {"MAX_BATCH_COST_CNY": "0.000001"}):
            report = inspect_batch([{"name": "a.png", "data": minimal_png()}, {"name": "b.png", "data": minimal_png()}], use_vlm=True, client=client)
        self.assertEqual(len(attempts), 1)
        self.assertEqual(report["images"][1]["analysis_mode"], "local_rules")
        self.assertIn("BUDGET-LOCAL-FALLBACK", {i["rule_id"] for i in report["images"][1]["issues"]})
        self.assertNotIn("secret", json.dumps(report))

    def test_no_key_never_calls_transport(self):
        def forbidden(*args):
            raise AssertionError("不应访问 transport")
        client = OpenCSGClient("", transport=forbidden)
        result = inspect_image("demo.png", minimal_png(), use_vlm=True, use_llm_advice=True, client=client)
        self.assertEqual(result["analysis_mode"], "local_rules")
        self.assertEqual(result["advice_source"], "local_rules")

    def test_advice_uses_text_model_and_logs_cost(self):
        def transport(url, headers, payload, timeout):
            self.assertEqual(payload["model"], "deepseek-v4.1-flash-1214")
            return 200, {}, success_body(json.dumps({"steps": ["整改"], "release_statement": "声明", "batch_order": ["先改"]}), 1000, 100)
        client = OpenCSGClient("secret", transport=transport)
        result = inspect_image("demo.png", minimal_png(), use_llm_advice=True, client=client)
        self.assertEqual(result["advice_source"], "deepseek-v4.1-flash-1214")
        self.assertEqual(result["remediation_advice"]["steps"], ["整改"])
        self.assertAlmostEqual(result["model_calls"][0]["cost_cny"], 0.00154)


if __name__ == "__main__":
    unittest.main()
