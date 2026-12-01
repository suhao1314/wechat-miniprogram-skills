import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_miniprogram_packages.py"


class PackageAuditTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.measured = self.project / "measured.json"
        self.write("project.config.json", {
            "miniprogramRoot": "client/",
            "cloudfunctionRoot": "client/cloud/",
            "setting": {"minified": True, "minifyWXML": True},
            "packOptions": {
                "ignore": [{"type": "folder", "value": "ASSETS"},
                           {"type": "prefix", "value": "backup/"},
                           {"type": "regexp", "value": "\\.DEBUG$"},
                           {"type": "suffix", "value": ".bak"},
                           {"type": "future", "value": "other"}],
                "include": [{"type": "file", "value": "ASSETS/KEEP.PNG"}],
            },
        })
        self.write("project.private.config.json", {"setting": {"minified": False}})
        self.write("client/app.json", {"subpackages": [{"root": "page-extra/", "independent": True}]})
        for name in ("client/assets/unused.png", "client/assets/keep.png", "client/cloud/backend.js",
                     "client/node_modules/dependency.js", "client/miniprogram_npm/dependency.js",
                     "client/page-extra/index.js", "client/backup/archive", "client/drop.debug",
                     "client/test.bak", "outside/ignore.js"):
            self.write(name, "_" * 60)

    def write(self, name, content):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content) if isinstance(content, dict) else content, encoding="utf-8")

    def run_audit(self, *args):
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), str(self.project), *args],
            capture_output=True, encoding="utf-8", check=False,
        )

    def measure(self, packages, *args):
        self.write("measured.json", {"source": "fixture build 1", "packages": packages})
        return self.run_audit("--measured", str(self.measured), *args)

    def ci_receipt(self, *entries):
        self.write("measured.json", {
            "subPackageInfo": [{"name": name, "size": size} for name, size in entries],
            "pluginInfo": [{"name": "unrelated demo marker"}],
        })
        return self.run_audit("--measured", str(self.measured), "--require-measured",
                              "--package-limit-bytes", "100", "--total-limit-bytes", "180")

    def test_source_inventory_and_private_compression_conflict(self):
        result = self.run_audit("--package-limit-bytes", "100", "--top", "10")
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ("minified = true (project.config.json)", "project.private.config.json 声明 false",
                     "minified 不支持私有覆盖", "assets/keep.png",
                     "miniprogram_npm/dependency.js", "page-extra/index.js", "超限",
                     "排除 4 个文件，240 字节", "规则类型未模拟", "实测包体未验证"):
            self.assertIn(text, result.stdout)
        for name in ("unused.png", "backend.js", "backup/archive", "drop.debug", "test.bak", "outside/ignore.js"):
            self.assertNotIn(name, result.stdout)

    def test_measured_gate_checks_packages_total_and_warning(self):
        args = ("--require-measured", "--package-limit-bytes", "100", "--total-limit-bytes", "175")
        passed = self.measure({"__MAIN__": 85, "page-extra": 90}, *args)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertIn("page-extra  90 字节  临界", passed.stdout)
        self.assertIn("总量  175 字节  临界", passed.stdout)
        package_fail = self.measure({"__MAIN__": 10, "page-extra": 101}, *args)
        self.assertNotEqual(package_fail.returncode, 0)
        self.assertIn("page-extra  101 字节  超限", package_fail.stdout)
        total_fail = self.measure({"__MAIN__": 100, "page-extra": 100}, *args)
        self.assertNotEqual(total_fail.returncode, 0)
        self.assertIn("总量  200 字节  超限", total_fail.stdout)

    def test_measurement_requires_entries_integer_sizes_and_total_limit(self):
        self.assertNotEqual(self.run_audit("--require-measured").returncode, 0)
        incomplete = self.measure({"__MAIN__": 10, "stale-extra": 10})
        self.assertNotEqual(incomplete.returncode, 0)
        self.assertIn("缺少 ['page-extra']，多余 ['stale-extra']", incomplete.stderr)
        invalid = self.measure({"__MAIN__": True, "page-extra": 10})
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("正整数字节数", invalid.stderr)
        no_total = self.measure({"__MAIN__": 10, "page-extra": 10}, "--require-measured")
        self.assertNotEqual(no_total.returncode, 0)
        self.assertIn("总量门禁缺少适用限额", no_total.stdout)

    def test_nested_or_escaping_package_roots_are_rejected(self):
        for roots in (["page-extra", "page-extra/child"], ["../outside"]):
            self.write("client/app.json", {"subPackages": [{"root": root} for root in roots]})
            self.assertNotEqual(self.run_audit().returncode, 0)

    def test_absolute_miniprogram_root_is_rejected(self):
        self.write("project.config.json", {"miniprogramRoot": "/"})
        self.write("app.json", {"pages": []})
        result = self.run_audit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("miniprogramRoot 路径越界或无效", result.stderr)

    def test_ci_receipt_maps_names_and_gates_on_reported_full_package(self):
        self.write("client/app.json", {"subPackages": [{"root": "page-extra/", "name": "extra"}]})
        result = self.ci_receipt(("__APP__", 80), ("extra/", 90), ("__FULL__", 181))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("各包合计  170 字节", result.stdout)
        self.assertIn("整包（CI __FULL__）  181 字节  超限", result.stdout)
        self.assertIn("page-extra  90 字节", result.stdout)
        self.assertNotIn("unrelated demo marker", result.stdout + result.stderr)
        no_full = self.ci_receipt(("__APP__", 80), ("page-extra/", 90))
        self.assertEqual(no_full.returncode, 0, no_full.stderr)
        self.assertIn("总量  170 字节  临界", no_full.stdout)
        exact_full = self.ci_receipt(("__APP__", 90), ("extra", 90), ("__FULL__", 180))
        self.assertEqual(exact_full.returncode, 0, exact_full.stderr)
        inconsistent = self.ci_receipt(("__APP__", 80), ("extra", 90), ("__FULL__", 89))
        self.assertNotEqual(inconsistent.returncode, 0)
        self.assertIn("__FULL__ 小于最大单包", inconsistent.stderr)

    def test_ci_receipt_rejects_ambiguous_duplicate_or_missing_entries(self):
        self.write("client/app.json", {"subPackages": [{"root": "page-extra/", "name": "extra"}]})
        duplicate = self.ci_receipt(("__APP__", 10), ("extra", 80), ("page-extra/", 90))
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn("重复记录包", duplicate.stderr)
        incomplete = self.ci_receipt(("__APP__", 10), ("__FULL__", 100))
        self.assertNotEqual(incomplete.returncode, 0)
        self.assertIn("缺少 ['page-extra']", incomplete.stderr)
        self.write("client/app.json", {"subPackages": [{"root": "page-extra", "name": "extra"},
                                                        {"root": "assets", "name": "extra"}]})
        ambiguous = self.ci_receipt(("__APP__", 10), ("extra", 30), ("assets", 40))
        self.assertNotEqual(ambiguous.returncode, 0)
        self.assertIn("包名未知或有歧义", ambiguous.stderr)

    def test_trace_js_finds_main_and_subpackage_static_references(self):
        self.write("client/lib/value.js", "export const value = 42;")
        self.write("client/app.js", "\n".join((
            '// require("./lib/value")',
            '/* import value from "./lib/value" */',
            'const message = "require(\'./lib/value\')";',
            "const template = \x60require('./lib/value')\x60;",
            'const selected = require(/* 在调用中插入注释 */ "./lib/value");',
            'adapter.require("./lib/value");',
            'import("./lib/value");',
        )))
        self.write("client/page-extra/index.js", "\n".join((
            'import { value',
            '} from "../lib/value.js";',
            'import "../lib/value";',
        )))
        result = self.run_audit("--top", "0", "--trace-js", "lib/value.js")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("__MAIN__  app.js:5  ./lib/value", result.stdout)
        self.assertIn("page-extra  page-extra/index.js:1  ../lib/value.js", result.stdout)
        self.assertIn("page-extra  page-extra/index.js:3  ../lib/value", result.stdout)
        self.assertEqual(result.stdout.count("app.js:"), 1)

    def test_trace_js_no_match_does_not_suggest_deleting_file(self):
        result = self.run_audit("--top", "0", "--trace-js", "page-extra/index.js")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("保留文件并核对真实依赖", result.stdout)
        invalid = self.run_audit("--top", "0", "--trace-js", "../outside.js")
        self.assertNotEqual(invalid.returncode, 0)


if __name__ == "__main__":
    unittest.main()
