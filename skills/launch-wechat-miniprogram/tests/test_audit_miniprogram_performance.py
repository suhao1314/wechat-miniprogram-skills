from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1]
AUDIT = SKILL / "scripts" / "audit_miniprogram_performance.py"


class PerformanceAuditTests(unittest.TestCase):
    def run_audit(self, project: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(AUDIT), str(project), *args],
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    def test_default_sample_and_explicit_selection(self):
        project = SKILL / "assets" / "signup-demo"
        result = self.run_audit(project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("L1", result.stdout)
        self.assertIn("pages/signup/index", result.stdout)
        self.assertNotIn("pages/ui-cases/index", result.stdout)

        result = self.run_audit(project, "--page", "/pages/ui-cases/index")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pages/ui-cases/index", result.stdout)
        self.assertNotIn("pages/signup/index", result.stdout)

    def test_subpackage_and_concrete_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            mini = project / "mini"
            page = mini / "extra" / "item"
            page.mkdir(parents=True)
            (project / "project.config.json").write_text('{"miniprogramRoot": "mini"}', encoding="utf-8")
            (mini / "app.json").write_text(json.dumps({
                "pages": ["first/index", "entry/index", "tab/index"],
                "entryPagePath": "entry/index",
                "tabBar": {"list": [{"pagePath": "tab/index"}, {"pagePath": "entry/index"}]},
                "subpackages": [{"root": "extra", "pages": ["item/index"]}],
            }), encoding="utf-8")
            (mini / "app.js").write_text("App({ onLaunch() { wx.request({}); } });", encoding="utf-8")
            (page / "index.ts").write_text(
                "Page({\n"
                "  async onLoad() {\n"
                "    // await wx.request({});\n"
                "    const text = 'wx.setStorageSync()';\n"
                "    wx.getStorageSync('state');\n"
                "    await wx.request({});\n"
                "    await wx.cloud.callFunction({});\n"
                "    this.refresh();\n"
                "  },\n"
                "  onShow() { this.refresh(); }\n"
                "});\n",
                encoding="utf-8",
            )
            (page / "index.wxml").write_text(
                "<!-- skeleton -->\n"
                '<image\n wx:for="{{list}}" src="{{item.cover}}" />\n'
                '<image src="/large.png" />\n',
                encoding="utf-8",
            )
            (mini / "large.png").write_bytes(b"0" * (151 * 1024))

            result = self.run_audit(project, "--page", "extra/item/index")
            self.assertEqual(result.returncode, 0, result.stderr)
            for code in ("ENTRY_NETWORK", "ENTRY_AWAITS", "ENTRY_SYNC_STORAGE", "REPEATED_ENTRY_CALL",
                         "FIRST_CONTENT_STATE", "REPEATED_IMAGE", "LOCAL_IMAGE_SIZE"):
                self.assertIn(f"[{code}]", result.stdout)
            self.assertIn(f"{page / 'index.ts'}:5", result.stdout)
            self.assertNotIn("[STORAGE_REFERENCE]", result.stdout)
            self.assertNotIn("[SKELETON_REFERENCE]", result.stdout)
            self.assertNotIn("entry/index", result.stdout)

            for route in ("entry/index", "tab/index"):
                route_file = mini / route
                route_file.parent.mkdir()
                route_file.with_suffix(".js").write_text("Page({});", encoding="utf-8")
                route_file.with_suffix(".wxml").write_text("<app-skeleton />", encoding="utf-8")
            result = self.run_audit(project)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.count("[SKELETON_REFERENCE]"), 2)
            self.assertEqual(result.stdout.count("页面范围：entry/index"), 1)
            self.assertIn("页面范围：tab/index", result.stdout)
            self.assertNotIn("first/index", result.stdout)

            result = self.run_audit(project, "--page", "extra/missing")
            self.assertEqual(result.returncode, 2)
            self.assertIn("extra/missing", result.stderr)


if __name__ == "__main__":
    unittest.main()
