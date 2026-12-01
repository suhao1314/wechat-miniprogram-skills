#!/usr/bin/env python3
"""只读估算小程序源码包体，并用已有实测字节数核对限额。"""

from __future__ import annotations

import argparse
from collections import Counter
import glob
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys


MAIN = "__MAIN__"
COMPRESSION = ("minified", "minifyWXSS", "minifyWXML")
BUILD_SETTINGS = ("useCompilerModule", "useCompilerPlugins", "es6", "enhance",
                  "ignoreUploadUnusedFiles", "packNpmManually", "uploadWithSourceMap")
JS_TOKEN = re.compile(r"""
    (?P<skip>//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z)|\x60(?:\\[\s\S]|[^\x60\\])*(?:\x60|\Z))
    | (?P<string>'(?:\\[\s\S]|[^'\\\r\n])*'|"(?:\\[\s\S]|[^"\\\r\n])*")
    | (?P<word>[$\w]+)
    | (?P<symbol>[^\s])
""", re.VERBOSE)


def unique_keys(pairs: list[tuple]) -> dict:
    """拒绝 JSON 重复键，避免配置或实测项被悄悄覆盖。"""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 重复键 {key}")
        result[key] = value
    return result


def read_object(path: Path, optional: bool = False) -> dict:
    """读取带或不带 BOM 的 JSON 对象。"""
    if optional and not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} 必须是 JSON 对象")
    return value


def normalized_path(value: object, label: str, allow_root: bool = False) -> PurePosixPath:
    """规范化相对路径并拒绝绝对路径和上级路径。"""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 需要非空相对路径")
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or ":" in value or (not path.parts and not allow_root):
        raise ValueError(f"{label} 路径越界或无效")
    return path


def inside_directory(root: Path, relative: PurePosixPath) -> Path:
    """核对解析后的路径仍处于项目目录内。"""
    path = root.joinpath(*relative.parts).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"{relative} 指向目录外")
    return path


def package_roots(app: dict, root: Path) -> dict[str, PurePosixPath]:
    """读取分包目录并排除无法唯一归属的配置。"""
    variants = [app[key] for key in ("subPackages", "subpackages") if key in app]
    if len(variants) == 2 and variants[0] != variants[1]:
        raise ValueError("subPackages 和 subpackages 声明不同")
    entries = variants[0] if variants else []
    if not isinstance(entries, list):
        raise ValueError("分包声明必须是数组")
    packages = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("每个分包声明必须是对象")
        package = normalized_path(entry.get("root"), "分包 root")
        name = package.as_posix()
        if name == MAIN or any(package == parent or package.is_relative_to(parent)
                              or parent.is_relative_to(package) for parent in packages.values()):
            raise ValueError(f"分包根目录重复、嵌套或使用保留名 {name}")
        if not inside_directory(root, package).is_dir():
            raise ValueError(f"找不到分包根目录 {name}")
        packages[name] = package
    return packages


def rules(options: dict, key: str, notes: list[str]) -> list:
    """为源码估算构造相对路径匹配规则。"""
    entries = options.get(key, [])
    if not isinstance(entries, list):
        raise ValueError(f"packOptions.{key} 必须是数组")
    matchers = []
    for index, rule in enumerate(entries):
        label = f"packOptions.{key}[{index}]"
        if not isinstance(rule, dict) or not isinstance(rule.get("value"), str) or not rule["value"]:
            raise ValueError(f"{label} 必须声明 type 和非空字符串 value")
        kind, raw = rule.get("type"), rule["value"]
        value = raw.replace("\\", "/").lstrip("/").lower()
        if kind == "file":
            matchers.append(lambda path, value=value: path.lower() == value)
        elif kind == "folder":
            prefix = value.rstrip("/") + "/"
            matchers.append(lambda path, prefix=prefix: path.lower().startswith(prefix))
        elif kind == "suffix":
            matchers.append(lambda path, value=value: path.lower().endswith(value))
        elif kind == "prefix":
            matchers.append(lambda path, value=value: path.lower().startswith(value))
        elif kind == "glob" and hasattr(glob, "translate"):
            try:
                pattern = glob.translate(value, recursive=True, include_hidden=True, seps="/")
                matchers.append(re.compile(pattern, re.IGNORECASE).match)
            except re.error:
                notes.append(f"{label} 的 glob 未能模拟，请用开发者工具复核。")
                continue
            notes.append(f"{label} 用 Python 近似匹配 glob，请用开发者工具复核。")
        elif kind == "regexp":
            try:
                matchers.append(re.compile(raw, re.ASCII | re.IGNORECASE).search)
            except re.error:
                notes.append(f"{label} 的正则未能模拟，请用开发者工具复核。")
                continue
            notes.append(f"{label} 用 Python 近似匹配 JavaScript 正则，请用开发者工具复核。")
        else:
            notes.append(f"{label} 的规则类型未模拟，请用开发者工具复核。")
    return matchers


def report_settings(public: dict, private: dict, notes: list[str]) -> None:
    """列出公共和本地构建设置，标记压缩与编译风险。"""
    project_settings = public.get("setting", {})
    local_settings = private.get("setting", {})
    if not isinstance(project_settings, dict) or not isinstance(local_settings, dict):
        raise ValueError("两个配置文件的 setting 都必须是对象")
    print("代码压缩与构建设置")
    for key in COMPRESSION + BUILD_SETTINGS:
        if key in project_settings:
            value = project_settings[key]
            # 只展示布尔值，避免原样打印插件名或其他配置对象。
            rendered = str(value).lower() if type(value) is bool else "非布尔配置"
            print(f"  {key} = {rendered} (project.config.json)")
        else:
            print(f"  {key} = 未显式设置 (project.config.json)")
        if key in local_settings:
            local_value = local_settings[key]
            rendered = str(local_value).lower() if type(local_value) is bool else "非布尔配置"
            print(f"    project.private.config.json 声明 {rendered}")
            if key in COMPRESSION:
                notes.append(f"{key} 不支持私有覆盖，压缩按公共配置核对。")
            else:
                notes.append(f"{key} 存在私有设置，请在开发者工具确认是否生效。")
        if key in COMPRESSION and project_settings.get(key) is not True:
            notes.append(f"{key} 未在公共配置显式启用，请核对开发者工具默认值和上传压缩设置。")
    if project_settings.get("useCompilerModule") is False or local_settings.get("useCompilerModule") is False:
        notes.append("编译模块已关闭，改动前先验证旧机型语法兼容，避免只为缩小包体切换编译设置。")


def collect(root: Path, packages: dict[str, PurePosixPath], excluded: set[Path],
            ignore_rules: list, include_rules: list, notes: list[str]) -> tuple[dict, Counter]:
    """只读统计源码字节数，并按所属主包或分包归类。"""
    file_sizes = {name: [] for name in (MAIN, *packages)}
    ignored = Counter()

    def handle_error(error: OSError) -> None:
        """向上报告遍历故障，避免输出不完整的估算。"""
        raise error

    for directory, folders, files in os.walk(root, onerror=handle_error):
        path = Path(directory)
        for folder in folders[:]:
            candidate = path / folder
            if candidate in excluded or folder in {".git", "node_modules"}:
                folders.remove(folder)
                ignored["跳过目录"] += 1
            elif candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
                folders.remove(folder)
                ignored["跳过链接"] += 1
        for name in files:
            item = path / name
            if item.is_symlink():
                ignored["跳过链接"] += 1
                continue
            if item in excluded or name == ".git":
                continue
            relative = PurePosixPath(item.relative_to(root).as_posix())
            filename = relative.as_posix()
            size = item.stat().st_size
            if any(match(filename) for match in ignore_rules) and not any(match(filename) for match in include_rules):
                ignored["packOptions 排除字节"] += size
                ignored["packOptions 排除文件"] += 1
                continue
            package = next((key for key, prefix in packages.items() if relative.is_relative_to(prefix)), MAIN)
            file_sizes[package].append((size, filename))
    if ignored["跳过链接"]:
        notes.append("存在未读取的链接，实际打包范围请用开发者工具复核。")
    return file_sizes, ignored


def measured_packages(path: Path, app: dict, roots: dict[str, PurePosixPath]) -> tuple[str, dict, int | None]:
    """读取实测清单或 CI 回执，并验证包名、大小和完整性。"""
    measurement = read_object(path)
    full_size = None
    if "subPackageInfo" in measurement:
        source = "微信 CI subPackageInfo 回执"
        packages, full_size = ci_measurement(measurement, app, roots)
    else:
        source = measurement.get("source")
        packages = measurement.get("packages")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("实测文件的 source 需要注明构建来源和版本")
        if not isinstance(packages, dict):
            raise ValueError("实测文件的 packages 必须是包名到整数字节数的映射")
    expected = {MAIN, *roots}
    missing, extra = sorted(expected - packages.keys()), sorted(packages.keys() - expected)
    if missing or extra:
        raise ValueError(f"实测包名和当前项目不一致，缺少 {missing}，多余 {extra}")
    for name, size in packages.items():
        if type(size) is not int or size <= 0:
            raise ValueError(f"实测包 {name} 必须使用正整数字节数")
    if full_size is not None and full_size < max(packages.values()):
        raise ValueError("CI 回执 __FULL__ 小于最大单包，请核对同一次构建的统计口径和原始回执")
    return source.strip(), packages, full_size


def ci_measurement(receipt: dict, app: dict, roots: dict[str, PurePosixPath]) -> tuple[dict, int | None]:
    """将 CI 回执包名对应到源码分包，并单独提取整包大小。"""
    entries = receipt["subPackageInfo"]
    if not isinstance(entries, list):
        raise ValueError("CI 回执 subPackageInfo 必须是数组")
    aliases = {root: {root} for root in roots}
    for entry in app.get("subPackages", app.get("subpackages", [])):
        name = entry.get("name")
        if isinstance(name, str) and name.strip():
            root = normalized_path(entry["root"], "分包 root").as_posix()
            aliases.setdefault(name.rstrip("/"), set()).add(root)
    packages = {}
    full_size = None
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise ValueError(f"CI 回执 subPackageInfo[{index}] 缺少有效包名")
        size = entry.get("size")
        if type(size) is not int or size <= 0:
            raise ValueError(f"CI 回执 subPackageInfo[{index}].size 必须使用正整数字节数")
        name = entry["name"].rstrip("/")
        if name == "__FULL__":
            if full_size is not None or name in aliases:
                raise ValueError("CI 回执 __FULL__ 重复或与分包名称冲突")
            full_size = size
            continue
        if name == "__APP__":
            if name in aliases:
                raise ValueError("CI 回执 __APP__ 与分包名称冲突")
            root = MAIN
        else:
            matches = aliases.get(name, set())
            if len(matches) != 1:
                raise ValueError(f"CI 回执 subPackageInfo[{index}] 的包名未知或有歧义")
            root = next(iter(matches))
        if root in packages:
            raise ValueError(f"CI 回执重复记录包 {root}")
        packages[root] = size
    return packages, full_size


def status(size: int, limit: int | None, ratio: float) -> str:
    """按字节限额和预警比例判断容量状态。"""
    if limit is None:
        return "未设置限额"
    if size > limit:
        return "超限"
    if size >= ratio * limit:
        return "临界"
    return "低于预警线"


def static_js_imports(source: str):
    """枚举常见静态引用，跳过注释、模板和无关字符串。"""
    tokens = [token for token in JS_TOKEN.finditer(source) if token.lastgroup != "skip"]
    for index, token in enumerate(tokens):
        word = token.group()
        if word not in {"require", "import"} or (index and tokens[index - 1].group() == "."):
            continue
        following = tokens[index + 1:index + 4]
        if not following:
            continue
        first = following[0]
        literal = None
        if word == "require":
            if len(following) == 3 and first.group() == "(" and following[2].group() == ")":
                literal = following[1]
        elif first.lastgroup == "string":
            literal = first
        elif first.lastgroup == "word" or first.group() in {"{", "*"}:
            for position in range(index + 1, len(tokens) - 1):
                current = tokens[position].group()
                if current == "from":
                    literal = tokens[position + 1]
                    break
                if current in {";", "import", "export", "("}:
                    break
        if literal is not None and literal.lastgroup == "string":
            path = literal.group()[1:-1]
            if path.startswith(("./", "../")) and "\\" not in path:
                yield path, source.count("\n", 0, token.start()) + 1


def trace_js(root: Path, files: dict, target_path: str) -> None:
    """追踪已纳入估算的相对 JS 引用及其所属包。"""
    target = normalized_path(target_path, "--trace-js").as_posix()
    owners = {filename: package for package, entries in files.items() for _, filename in entries}
    if target not in owners or PurePosixPath(target).suffix.lower() != ".js":
        raise ValueError("--trace-js 需要指向已纳入源码估算的 .js 文件")
    print(f"\n静态相对引用追踪 {target}（{owners[target]}）")
    count = 0
    for filename, package in sorted(owners.items()):
        if PurePosixPath(filename).suffix.lower() not in {".js", ".ts", ".mjs", ".cjs", ".jsx", ".tsx"}:
            continue
        source = (root / filename).read_text(encoding="utf-8-sig", errors="replace")
        for imported, line in static_js_imports(source):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(filename), imported))
            candidates = (base, base + ".js", base + "/index.js")
            resolved = next((path for path in candidates if path in owners), None)
            if resolved == target:
                count += 1
                print(f"  {package}  {filename}:{line}  {imported}")
    if count == 0:
        print("未发现可解析的直接静态相对引用，保留文件并核对真实依赖。")
    print("动态引用、路径别名、框架或二次构建、间接分包归属，请结合微信开发者工具的依赖分析复核。")


def audit(args: argparse.Namespace) -> int:
    """输出源码巡检报告，并按实测输入判断是否达到限额。"""
    project = args.project_root.resolve()
    config_path = project / "project.config.json"
    private_path = project / "project.private.config.json"
    public = read_object(config_path, optional=True)
    private = read_object(private_path, optional=True)
    notes = []
    if not config_path.is_file():
        notes.append("缺少 project.config.json，按项目目录估算；请确认开发者工具实际导入目录。")
    if any(key in private for key in ("packOptions", "miniprogramRoot", "cloudfunctionRoot")):
        notes.append("本地配置含打包范围字段；静态清单依据公共配置，请在开发者工具复核范围。")
    mini_path = normalized_path(public.get("miniprogramRoot") or ".", "miniprogramRoot", allow_root=True)
    root = inside_directory(project, mini_path)
    app = read_object(root / "app.json")
    packages = package_roots(app, root)
    options = public.get("packOptions", {})
    if not isinstance(options, dict):
        raise ValueError("packOptions 必须是对象")
    if options.get("include"):
        notes.append("include 估算未应用微信允许的文件后缀限制，请用开发者工具检查实际纳入项。"
                     " https://developers.weixin.qq.com/miniprogram/dev/framework/structure")
    excluded = {config_path, private_path}
    cloud = public.get("cloudfunctionRoot")
    if cloud:
        cloud_path = inside_directory(project, normalized_path(cloud, "cloudfunctionRoot"))
        if root.is_relative_to(cloud_path) or any(
                inside_directory(root, sub).is_relative_to(cloud_path) for sub in packages.values()):
            raise ValueError("cloudfunctionRoot 与小程序或分包根目录重叠")
        excluded.add(cloud_path)
        print(f"云函数目录排除 {cloud_path.relative_to(project).as_posix()}")
    elif (root / "cloudfunctions").is_dir():
        notes.append("未配置 cloudfunctionRoot，cloudfunctions 目录仍计入估算，请检查实际打包范围。")
    report_settings(public, private, notes)
    if args.measured and args.measured.resolve().is_relative_to(root):
        notes.append("实测清单在源码目录内，请核对其是否误入包体；可把清单保存在源码目录之外。")
    files, ignored = collect(root, packages, excluded, rules(options, "ignore", notes),
                             rules(options, "include", notes), notes)
    print(f"\n源码估算目录 {root}")
    print("按 miniprogramRoot 内相对路径估算，packOptions.include 可覆盖 ignore。")
    print("跳过项目配置、已声明云函数、.git 和原始 node_modules，保留构建后的 miniprogram_npm。")
    print(f"packOptions 排除 {ignored['packOptions 排除文件']} 个文件，{ignored['packOptions 排除字节']:,} 字节。")
    print("源码字节用于定位风险，需另测编译包。编译、压缩、依赖及分包优化会改变包体。")
    print(f"单包检查限额 {args.package_limit_bytes:,} 字节（可按实际项目调整）。")
    if args.total_limit_bytes is not None:
        print(f"总量检查限额 {args.total_limit_bytes:,} 字节。")
    total = 0
    for name, entries in files.items():
        size = sum(size for size, _ in entries)
        total += size
        print(f"  {name}  {size:,} 字节  {status(size, args.package_limit_bytes, args.warning_ratio)}")
        for size, filename in sorted(entries, key=lambda pair: (-pair[0], pair[1]))[:args.top]:
            print(f"    {size:,}  {filename}")
    print(f"  总量  {total:,} 字节  {status(total, args.total_limit_bytes, args.warning_ratio)}")
    for note in notes:
        print(f"注意 {note}")
    if args.trace_js:
        trace_js(root, files, args.trace_js)
    if not args.measured:
        print("实测包体未验证。")
        return int(args.require_measured)
    source, measured, full_size = measured_packages(args.measured, app, packages)
    print(f"\n录入的实测包体来源 {source}")
    print("按录入的整数核算，请确认数据来自当前源码对应的一次构建及同一编译配置。")
    exceeded = False
    for name, size in measured.items():
        print(f"  {name}  {size:,} 字节  {status(size, args.package_limit_bytes, args.warning_ratio)}")
        exceeded |= size > args.package_limit_bytes
    total = sum(measured.values())
    if full_size is not None:
        print(f"  各包合计  {total:,} 字节")
        total = full_size
        total_label = "整包（CI __FULL__）"
    else:
        total_label = "总量"
    print(f"  {total_label}  {total:,} 字节  {status(total, args.total_limit_bytes, args.warning_ratio)}")
    if args.total_limit_bytes is None:
        print("总量门禁缺少适用限额。")
        return int(exceeded or args.require_measured)
    return int(exceeded or total > args.total_limit_bytes)


def main() -> int:
    """解析命令行参数并统一返回检查结果。"""
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="显示帮助并退出")
    parser.add_argument("project_root", type=Path, help="小程序项目根目录")
    parser.add_argument("--measured", type=Path,
                        help="微信 CI 的 subPackageInfo 回执，或包含 source 和 packages 的实测 JSON")
    parser.add_argument("--require-measured", action="store_true", help="缺少实测数据或总量上限时退出失败")
    parser.add_argument("--package-limit-bytes", type=int, default=2 * 1024**2,
                        help="单包上限（字节），默认 2097152")
    parser.add_argument("--total-limit-bytes", type=int,
                        help="当前项目适用的总量上限（字节），普通项目 31457280，服务商代开发项目 20971520")
    parser.add_argument("--warning-ratio", type=float, default=0.85, help="预警比例，默认 0.85")
    parser.add_argument("--top", type=int, default=5, help="每包展示的大文件数量，默认 5")
    parser.add_argument("--trace-js", help="追踪指定 .js 的静态相对引用，路径相对于 miniprogramRoot")
    args = parser.parse_args()
    if args.package_limit_bytes <= 0 or (args.total_limit_bytes is not None and args.total_limit_bytes <= 0):
        parser.error("容量上限必须是正整数")
    if not 0 < args.warning_ratio <= 1 or args.top < 0:
        parser.error("预警比例须大于 0 且不超过 1，大文件数量须大于等于 0")
    try:
        return audit(args)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"巡检无法完成 {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
