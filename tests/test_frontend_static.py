"""Offline checks for the static frontend and its real binary parser."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


class FrontendStaticTests(unittest.TestCase):
    def test_entry_resources_exist(self):
        for relative_path in ("web/index.html", "web/app.js", "web/styles.css"):
            with self.subTest(path=relative_path):
                path = ROOT / relative_path
                self.assertTrue(path.is_file(), f"missing frontend resource: {relative_path}")
                self.assertGreater(path.stat().st_size, 0, f"empty frontend resource: {relative_path}")

    @unittest.skipUnless(NODE, "Node.js is not available")
    def test_client_inspector_javascript_syntax(self):
        completed = subprocess.run(
            [NODE, "--check", str(WEB / "client_inspector.js")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            0,
            msg=f"node --check failed:\n{completed.stdout}\n{completed.stderr}",
        )

    @unittest.skipUnless(NODE, "Node.js is not available")
    def test_client_inspector_binary_fixtures(self):
        completed = subprocess.run(
            [NODE, str(ROOT / "tests" / "client_inspector.test.js")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            0,
            msg=f"client inspector tests failed:\n{completed.stdout}\n{completed.stderr}",
        )
        self.assertIn("client inspector tests passed", completed.stdout)


if __name__ == "__main__":
    unittest.main()
