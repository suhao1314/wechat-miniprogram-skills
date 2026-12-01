"""检查指定的小程序运行图片，也可导出一张压缩候选。"""

from __future__ import annotations

import argparse
from io import BytesIO
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import warnings

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None


RUNTIME_FORMATS = {".png": "PNG", ".jpg": "JPEG"}
OTHER_IMAGE_SUFFIXES = {
    ".jpeg", ".jpe", ".jfif", ".webp", ".gif", ".apng", ".avif", ".heic",
    ".heif", ".bmp", ".tiff", ".tif", ".ico", ".svg", ".svgz",
}
IGNORED_DIRECTORIES = {".git", ".svn", ".hg", "node_modules", "__pycache__"}


def dimensions(value: str) -> tuple[int, int]:
    """读取命令中的宽高条件。"""
    try:
        width, height = map(int, value.lower().split("x"))
        if min(width, height) < 1:
            raise ValueError
        return width, height
    except ValueError:
        raise argparse.ArgumentTypeError("请输入正整数宽高，例如 64x64") from None


def positive_int(value: str) -> int:
    """读取以 KiB 为单位的正整数上限。"""
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("请输入正整数")
    return number


def outside_size(actual: tuple[int, int], limit: tuple[int, int]) -> bool:
    """检查宽或高是否超过上限。"""
    return actual[0] > limit[0] or actual[1] > limit[1]


def image_paths(inputs: list[Path]):
    """按指定范围列出图片，避免重复检查同一路径。"""
    seen = set()
    for source in inputs:
        if source.is_file():
            candidates = [source]
        else:
            candidates = runtime_images(source)
        for path in candidates:
            # 保留仅大小写不同的路径，让后缀大小写问题可见。
            key = str(path.absolute())
            if key not in seen and not path.is_symlink():
                seen.add(key)
                yield path


def runtime_images(source: Path):
    """在一处运行素材目录里递归查找常见图片。"""
    for root, directories, files in os.walk(source, followlinks=False, onerror=raise_walk_error):
        directories[:] = sorted(
            name for name in directories
            if name not in IGNORED_DIRECTORIES and not is_directory_link(Path(root, name))
        )
        for name in sorted(files):
            suffix = Path(name).suffix.lower()
            if suffix in RUNTIME_FORMATS or suffix in OTHER_IMAGE_SUFFIXES:
                yield Path(root, name)


def is_directory_link(path: Path) -> bool:
    """识别目录链接和 Windows 联接点。"""
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def raise_walk_error(error: OSError) -> None:
    """遇到无法读取的目录时报错，避免漏检。"""
    raise error


def has_transparency(image: Image.Image) -> bool:
    """检查透明通道或格式记录的透明颜色。"""
    return "A" in image.getbands() or "a" in image.getbands() or "transparency" in image.info


def inspect_image(path: Path, args: argparse.Namespace) -> bool:
    """读取真实编码、像素和体积，报告源图的问题。"""
    problems = []
    byte_count = path.stat().st_size
    expected_format = RUNTIME_FORMATS.get(path.suffix)
    if not expected_format:
        problems.append("扩展名须为小写 .png 或 .jpg")
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            actual_format = image.format
            width, height = image.size
            image.load()
            if image.getexif().get(274, 1) in (5, 6, 7, 8):
                width, height = height, width
            animated = getattr(image, "is_animated", False)
            transparent = has_transparency(image)
            color_mode = image.mode
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        problems.append(f"位图无法读取： {error}")
        print(f"FAIL {path} | {byte_count:,} B | " + "; ".join(problems))
        return False

    if expected_format and actual_format != expected_format:
        problems.append(f"真实编码与扩展名不符： {path.suffix}")
    if animated:
        problems.append("动画图片需单独确认用途")
    if color_mode == "CMYK":
        problems.append("请在编辑器中转换 CMYK 为 sRGB 并复核颜色")
    if args.size and (width, height) != args.size:
        problems.append(f"目标为 {args.size[0]}x{args.size[1]} px")
    if args.max_size and outside_size((width, height), args.max_size):
        problems.append(f"超过 {args.max_size[0]}x{args.max_size[1]} px")
    if args.max_kib and byte_count > args.max_kib * 1024:
        problems.append(f"超过 {args.max_kib} KiB")
    status = "FAIL" if problems else "PASS"
    details = f"{actual_format}, {width}x{height} px, {byte_count:,} B"
    if transparent:
        details += ", 透明数据"
    if problems:
        details += " | " + "; ".join(problems)
    print(f"{status} {path} | {details}")
    return not problems


def optimize_image(source: Path, args: argparse.Namespace) -> None:
    """按指定格式和上限生成备选，不修改源图。"""
    output = args.output
    output_format = RUNTIME_FORMATS.get(output.suffix)
    if not output_format:
        raise ValueError("候选路径须以小写 .png 或 .jpg 结尾")
    if output.exists():
        raise FileExistsError(f"候选路径已存在，请换新路径： {output}")

    with Image.open(source) as original:
        if getattr(original, "is_animated", False) or getattr(original, "n_frames", 1) > 1:
            raise ValueError("源图包含动画或多帧，请在编辑器中单独处理")
        image = ImageOps.exif_transpose(original)
        alpha = has_transparency(image)
        if image.mode == "CMYK":
            raise ValueError("请先在编辑器中转换 CMYK 为 sRGB")
        if alpha and output_format == "JPEG":
            raise ValueError("源图带透明数据，请导出 .png 保留透明度")
        if args.max_size and outside_size(image.size, args.max_size):
            # 调色板图先转为常规颜色模式，再缩图以保留边缘与透明度。
            if image.mode == "P":
                image = image.convert("RGBA" if alpha else "RGB")
            elif alpha and "transparency" in image.info:
                image = image.convert("RGBA")
            image.thumbnail(args.max_size, Image.Resampling.LANCZOS)
        if args.size and image.size != args.size:
            raise ValueError(f"按方向校正后尺寸为 {image.width}x{image.height} px，请在编辑器中裁成目标大小")
        if output_format == "JPEG" and image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        options = {"optimize": True}
        if image.info.get("icc_profile"):
            options["icc_profile"] = image.info["icc_profile"]
        if output_format == "JPEG":
            options["quality"] = args.quality
            options["progressive"] = True
        encoded = BytesIO()
        image.save(encoded, format=output_format, **options)
        byte_count = encoded.getbuffer().nbytes
        source_bytes = source.stat().st_size
        if args.max_kib and byte_count > args.max_kib * 1024:
            raise ValueError(f"候选为 {byte_count:,} B， 超过 {args.max_kib} KiB")
        save_candidate(output, encoded.getbuffer())
        print(f"CANDIDATE {output} | {output_format}, {image.width}x{image.height} px, {source_bytes:,} B -> {byte_count:,} B")


def save_candidate(output: Path, data: memoryview) -> None:
    """完整写入临时文件后发布，失败时清理临时内容。"""
    with TemporaryDirectory(prefix=".miniapp-image-", dir=output.parent) as temporary:
        temporary_file = Path(temporary) / "candidate"
        temporary_file.write_bytes(data)
        if os.name == "nt":
            temporary_file.rename(output)
        else:
            # POSIX 的 rename 可以覆盖现有路径，链接操作会拒绝覆盖。
            os.link(temporary_file, output)


def main() -> int:
    """读取参数，并返回检查或导出结果。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="指定待查图片文件或运行图片目录")
    sizing = parser.add_mutually_exclusive_group()
    sizing.add_argument("--size", type=dimensions, help="校验精确宽高，例如 64x64")
    sizing.add_argument("--max-size", type=dimensions, help="设置宽高上限，例如 960x540。导出时保持比例缩至上限以内")
    parser.add_argument("--max-kib", type=positive_int, help="单张图片的文件体积上限（KiB）")
    parser.add_argument("--output", type=Path, help="从一张源图片导出到新的 .png 或 .jpg 路径")
    parser.add_argument("--quality", type=int, choices=range(1, 96), metavar="1-95", default=85, help="JPG 导出质量，默认 85")
    args = parser.parse_args()
    if Image is None:
        parser.exit(2, "当前 Python 缺少 Pillow，请用 python -m pip install Pillow 安装后重试。\n")
    for path in args.inputs:
        if is_directory_link(path):
            parser.error(f"请传入链接指向的实际路径： {path}")
        if not (path.is_file() or path.is_dir()):
            parser.error(f"图片文件或目录不存在： {path}")

    warnings.simplefilter("error", Image.DecompressionBombWarning)
    try:
        if args.output:
            if len(args.inputs) != 1 or not args.inputs[0].is_file():
                parser.error("使用 --output 时只传入一张源图片")
            optimize_image(args.inputs[0], args)
            return 0
        count = failures = 0
        for path in image_paths(args.inputs):
            count += 1
            if not inspect_image(path, args):
                failures += 1
        if count == 0:
            parser.error("指定范围里没有找到图片文件")
        print(f"L1 图片预检：共检查 {count} 张，{failures} 张需处理")
        return int(failures > 0)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        print(f"图片处理未完成： {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
