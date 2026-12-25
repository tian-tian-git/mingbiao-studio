import json
import unittest

from studio.report import export_report, report_csv, report_html, safe_cell


class ReportTests(unittest.TestCase):
    def test_formula_prefixes_are_escaped(self):
        for prefix in ("=", "+", "-", "@"):
            self.assertTrue(safe_cell(prefix + "1").startswith("'"))

    def test_normal_csv_cell_unchanged(self):
        self.assertEqual(safe_cell("正常中文"), "正常中文")

    def test_csv_has_excel_bom(self):
        self.assertTrue(report_csv({"images": []}).startswith(b"\xef\xbb\xbf"))

    def test_html_escapes_model_text(self):
        report = {"images": [{"file_name": "x.png", "issues": [], "remediation_advice": {"steps": ["<script>alert(1)</script>"]}, "model_calls": []}]}
        text = report_html(report).decode()
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertIn("&lt;script&gt;", text)

    def test_html_contains_print_style(self):
        self.assertIn(b"@media print", report_html({"images": []}))

    def test_json_remains_unicode(self):
        self.assertIn("明标", export_report({"product": "明标", "images": []}, "json")[0].decode())

    def test_unknown_format_rejected(self):
        with self.assertRaises(ValueError):
            export_report({}, "xml")

    def test_export_mime_and_filename(self):
        _, mime, name = export_report({"images": []}, "csv")
        self.assertIn("text/csv", mime)
        self.assertTrue(name.endswith(".csv"))

    def test_serializes_nested_advice_in_csv(self):
        report = {"images": [{"file_name": "a.png", "issues": [], "visual_check": {}, "remediation_advice": {"steps": ["整改"]}, "model_calls": []}]}
        text = report_csv(report).decode("utf-8-sig")
        self.assertIn("整改", text)
        self.assertIn("steps", text)


if __name__ == "__main__":
    unittest.main()
