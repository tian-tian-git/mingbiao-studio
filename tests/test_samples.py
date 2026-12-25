import json
import unittest
from pathlib import Path

from studio.pipeline import inspect_batch

ROOT = Path(__file__).resolve().parents[1]


class SampleRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.expected = json.loads((ROOT / "tests/fixtures/expected_results.json").read_text(encoding="utf-8"))
        cls.public = json.loads((ROOT / "samples/public_meta.json").read_text(encoding="utf-8"))
        images = []
        for sample in cls.public:
            filename = sample["filename"]
            images.append({
                "name": filename, "data": (ROOT / "samples" / filename).read_bytes(),
                "media_type": "image/jpeg" if filename.endswith(".jpg") else "image/png",
                "sample_id": sample["id"], "visual_hint": cls.expected[sample["id"]]["visual_hint"],
            })
        cls.report = inspect_batch(images)
        cls.actual = {item["sample_id"]: item for item in cls.report["images"]}

    def test_exactly_12_nonempty_samples(self):
        self.assertEqual(len(self.public), 12)
        for sample in self.public:
            path = ROOT / "samples" / sample["filename"]
            self.assertGreater(path.stat().st_size, 10_000)

    def test_public_metadata_has_no_standard_answers(self):
        allowed = {"id", "title", "scenario_desc", "filename"}
        for sample in self.public:
            self.assertEqual(set(sample), allowed)

    def test_all_sample_status_counts_and_rules_match(self):
        self.assertEqual(len(self.expected), 12)
        for sample_id, expected in self.expected.items():
            with self.subTest(sample=sample_id):
                actual = self.actual[sample_id]
                self.assertEqual(actual["overall_status"], expected["expected_status"])
                self.assertEqual(actual["metadata_label_count"], expected["metadata_label_count"])
                rules = {item["rule_id"] for item in actual["issues"]}
                self.assertTrue(set(expected["key_rule_ids"]).issubset(rules))
                self.assertEqual(actual["analysis_mode"], "local_rules")
                self.assertEqual(actual["model_calls"], [])

    def test_visual_geometry_matches_independent_expectations(self):
        for sample_id, expected in self.expected.items():
            with self.subTest(sample=sample_id):
                visual = self.actual[sample_id]["visual_check"]
                self.assertEqual(visual["font_height_px"], expected["visual"]["font_height_px"])
                self.assertEqual(visual["font_height_ratio"], expected["visual"]["font_height_ratio"])
                self.assertEqual(visual["source"], "offline_fixture")

    def test_batch_summary_is_honest_local_mode(self):
        self.assertEqual(self.report["analysis_mode"], "local_rules")
        self.assertEqual(self.report["summary"]["total"], 12)
        self.assertEqual(self.report["summary"]["cost_cny"], 0)
        self.assertEqual(self.report["model_call_log"], [])


if __name__ == "__main__":
    unittest.main()
