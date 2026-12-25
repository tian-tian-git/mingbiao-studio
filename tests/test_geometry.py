import unittest

from studio.geometry import evaluate_visual, normalize_bbox, text_has_required_elements


class GeometryTests(unittest.TestCase):
    def test_54_px_on_1080_passes(self):
        result = evaluate_visual({"present": True, "visible_label_text": "AI生成", "bbox": [800, 1000, 1040, 1054], "coordinate_system": "pixel"}, 1080, 1080)
        self.assertAlmostEqual(result["font_height_ratio"], 0.05)
        self.assertNotIn("GB-5.2-font-height", {i["rule_id"] for i in result["issues"]})

    def test_53_9_px_on_1080_fails(self):
        result = evaluate_visual({"present": True, "visible_label_text": "AI生成", "bbox": [800, 1000, 1040, 1053.9], "coordinate_system": "pixel"}, 1080, 1080)
        self.assertIn("GB-5.2-font-height", {i["rule_id"] for i in result["issues"]})

    def test_center_position_fails(self):
        result = evaluate_visual({"present": True, "visible_label_text": "AI生成", "bbox": [450, 500, 630, 560], "coordinate_system": "pixel"}, 1080, 1080)
        self.assertFalse(result["is_at_edge"])
        self.assertIn("GB-5.2-position", {i["rule_id"] for i in result["issues"]})

    def test_corner_position_passes(self):
        result = evaluate_visual({"present": True, "visible_label_text": "AI合成", "bbox": [800, 900, 1000, 960], "coordinate_system": "pixel"}, 1080, 1080)
        self.assertTrue(result["is_at_edge"])

    def test_thousand_coordinate_bbox(self):
        box, system = normalize_bbox([100, 200, 500, 400], 2000, 1000, field="bbox_2d")
        self.assertEqual(system, "thousand")
        self.assertEqual(box, [200, 200, 1000, 400])

    def test_normalized_bbox(self):
        box, system = normalize_bbox([0.1, 0.2, 0.5, 0.4], 2000, 1000)
        self.assertEqual(system, "normalized")
        self.assertEqual(box, [200, 200, 1000, 400])

    def test_explicit_thousand_bbox(self):
        box, system = normalize_bbox([0, 0, 500, 54], 1080, 1080, "thousand", "bbox")
        self.assertEqual(system, "thousand")
        self.assertAlmostEqual(box[3], 58.32)

    def test_ai_text_case_insensitive(self):
        self.assertEqual(text_has_required_elements("ai合成内容"), (True, True))
        self.assertEqual(text_has_required_elements("AI绘图"), (True, False))
        self.assertEqual(text_has_required_elements("人工智能生成"), (True, True))

    def test_missing_box_does_not_hard_fail_font(self):
        result = evaluate_visual({"present": False}, 1080, 1440)
        self.assertIsNone(result["font_height_ratio"])
        self.assertEqual([i["severity"] for i in result["issues"]], ["warning"])

    def test_invalid_box_requires_review(self):
        result = evaluate_visual({"present": True, "bbox": [1, 2]}, 1080, 1080)
        self.assertEqual(result["issues"][0]["rule_id"], "GB-5.2-bbox-invalid")

    def test_text_elements_and_low_contrast(self):
        result = evaluate_visual({"present": True, "visible_label_text": "AI绘图", "bbox": [1, 1, 100, 60], "background_contrast": "low"}, 1080, 1080)
        ids = {i["rule_id"] for i in result["issues"]}
        self.assertIn("GB-5.1-text-elements", ids)
        self.assertIn("GB-5.1-contrast", ids)

    def test_shortest_side_uses_portrait_width(self):
        result = evaluate_visual({}, 1080, 1440)
        self.assertEqual(result["min_required_font_px"], 54)


if __name__ == "__main__":
    unittest.main()
