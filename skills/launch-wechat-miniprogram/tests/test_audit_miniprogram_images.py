import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

try:
    from PIL import Image
except ImportError:
    Image = None


AUDIT = Path(__file__).resolve().parents[1] / "scripts" / "audit_miniprogram_images.py"


@unittest.skipIf(Image is None, "Pillow image fixtures require Pillow")
class ImageAuditTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.assets = Path(temporary.name)

    def run_audit(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(AUDIT), *map(str, args)],
            capture_output=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            check=False,
        )

    def test_policy_reports_dimensions_budget_and_true_format(self):
        Image.new("RGB", (64, 32), "white").save(self.assets / "upper.PNG")
        Image.new("RGB", (32, 16), "white").save(self.assets / "misnamed.jpg", format="PNG")
        Image.new("RGB", (96, 64), "white").save(self.assets / "large.png", compress_level=0)
        (self.assets / "broken.png").write_bytes(b"not an image")
        dependency = self.assets / "node_modules"
        dependency.mkdir()
        (dependency / "ignored.png").write_bytes(b"ignored")

        result = self.run_audit(self.assets, "--max-size", "64x32", "--max-kib", 1)

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("扩展名须为小写 .png 或 .jpg", result.stdout)
        self.assertIn("真实编码与扩展名不符： .jpg", result.stdout)
        self.assertIn("超过 64x32 px; 超过 1 KiB", result.stdout)
        self.assertIn("位图无法读取", result.stdout)
        self.assertIn("共检查 4 张", result.stdout)
        self.assertNotIn("ignored.png", result.stdout)

    def test_candidate_smaller_and_keeps_alpha_and_source(self):
        original = self.assets / "source.PNG"
        output = self.assets / "optimized.png"
        Image.new("RGBA", (128, 64), (20, 40, 80, 90)).save(original, compress_level=0)
        original_bytes = original.read_bytes()
        result = self.run_audit(original, "--output", output, "--max-size", "64x64", "--max-kib", 1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertLess(output.stat().st_size, len(original_bytes))
        with Image.open(output) as image:
            self.assertEqual(image.size, (64, 32))
            self.assertEqual(image.getchannel("A").getextrema(), (90, 90))
        self.assertEqual(self.run_audit(output, "--size", "64x32").returncode, 0)
        self.assertEqual(self.run_audit(output, "--size", "32x32").returncode, 1)
        self.assertIn("候选路径已存在", self.run_audit(original, "--output", output).stderr)
        jpeg = self.assets / "loses-alpha.jpg"
        self.assertIn("透明数据", self.run_audit(original, "--output", jpeg).stderr)
        self.assertFalse(jpeg.exists())

    def test_refuses_to_flatten_animation(self):
        original = self.assets / "motion.gif"
        other_frame = Image.new("RGB", (20, 20), "blue")
        Image.new("RGB", (20, 20), "red").save(original, save_all=True, append_images=[other_frame])
        self.assertIn("动画图片需单独确认用途", self.run_audit(original).stdout)
        output = self.assets / "motion.png"
        self.assertEqual(self.run_audit(original, "--output", output).returncode, 2)
        self.assertFalse(output.exists())

    def test_jpeg_export_preserves_display_orientation(self):
        source = self.assets / "rotated.jpg"
        output = self.assets / "normalized.jpg"
        image = Image.new("RGB", (12, 30), "white")
        exif = image.getexif()
        exif[274] = 6
        image.save(source, exif=exif)

        self.assertEqual(self.run_audit(source, "--size", "30x12").returncode, 0)
        self.assertEqual(self.run_audit(source, "--output", output, "--size", "30x12").returncode, 0)
        with Image.open(output) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (30, 12))
            self.assertEqual(image.getexif().get(274, 1), 1)

    def test_write_failure_keeps_source_and_leaves_no_partial_output(self):
        source = self.assets / "original.png"
        Image.new("RGB", (20, 15), "white").save(source)
        before = source.read_bytes()
        target = self.assets / "candidate.png"
        save_candidate = runpy.run_path(str(AUDIT))["save_candidate"]

        def partial_write(path, data):
            with path.open("wb") as stream:
                stream.write(data[:1])
            raise OSError("simulated write failure")

        with patch.object(Path, "write_bytes", partial_write):
            with self.assertRaisesRegex(OSError, "simulated write failure"):
                save_candidate(target, memoryview(before))
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(list(self.assets.iterdir()), [source])

    def test_help_explains_typical_options_in_chinese(self):
        result = self.run_audit("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("校验精确宽高", result.stdout)
        self.assertIn("单张图片的文件体积上限", result.stdout)
        self.assertIn("源图片导出到新的", result.stdout)
