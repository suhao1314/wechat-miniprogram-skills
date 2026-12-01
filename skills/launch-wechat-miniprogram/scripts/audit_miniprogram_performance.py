#!/usr/bin/env python3
"""只读初查微信小程序关键页的性能候选（L1 静态证据）。"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Keep the CLI read-only even if Python would otherwise create a local import cache.
if __name__ == "__main__":
    sys.dont_write_bytecode = True

from validate_miniprogram_artifacts import SCRIPT_EXTENSIONS, Validator


JS_TEXT = re.compile(r"//[^\n]*|/\*[\s\S]*?\*/|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`")
ENTRY_HOOK = re.compile(r"\b(onLaunch|onLoad|onShow)\s*(?::\s*(?:async\s+)?function\s*)?\([^)]*\)\s*\{")
NETWORK_CALL = r"wx\s*\.\s*(?:request|downloadFile|cloud\s*\.\s*(?:callFunction|getTempFileURL))\s*\("
NETWORK = re.compile(r"\b" + NETWORK_CALL)
CACHE = re.compile(r"\bwx\s*\.\s*(?:getStorage|setStorage|removeStorage)(?:Sync)?\s*\(")
SYNC_CACHE = re.compile(r"\bwx\s*\.\s*(?:getStorage|setStorage|removeStorage)Sync\s*\(")
SKELETON = re.compile(r"\b[a-z\d-]*skeleton[a-z\d-]*\b", re.I)
IMAGE = re.compile(r"<image(?=[\s/>])(?:\"[^\"]*\"|'[^']*'|[^'\"<>])*?>", re.I)
IMAGE_SIZE_HINT = 150 * 1024


def normalize_route(route: str) -> str:
    return route.strip().strip("/")


def route_list(raw_pages: object) -> list[str]:
    if not isinstance(raw_pages, list):
        return []
    return [normalize_route(page) for page in raw_pages if isinstance(page, str) and normalize_route(page)]


def select_routes(app: dict, requested: list[str]) -> tuple[list[str], list[str]]:
    """按 app.json 验证并选页，保留入口和底栏的声明顺序。"""
    main_pages = route_list(app.get("pages"))
    registered = set(main_pages)
    packages = app.get("subPackages", app.get("subpackages"))
    if isinstance(packages, list):
        for package in packages:
            if isinstance(package, dict) and isinstance(package.get("root"), str):
                root = normalize_route(package["root"])
                if root:
                    registered.update(f"{root}/{page}" for page in route_list(package.get("pages")))

    if requested:
        selected = [normalize_route(route) for route in requested]
    else:
        entry = app.get("entryPagePath")
        selected = route_list([entry]) if entry else main_pages[:1]
        tab_bar = app.get("tabBar")
        tabs = tab_bar.get("list") if isinstance(tab_bar, dict) else None
        if isinstance(tabs, list):
            selected.extend(route_list([tab.get("pagePath") for tab in tabs if isinstance(tab, dict)]))

    selected = list(dict.fromkeys(selected))
    return [route for route in selected if route in registered], [
        route for route in selected if route not in registered
    ]


def mask_text(source: str, pattern: re.Pattern[str]) -> str:
    """屏蔽注释或字符串，保留候选在原文件中的位置。"""
    return pattern.sub(lambda match: re.sub(r"[^\n]", " ", match.group()), source)


def checked_path(root: Path, name: str) -> Path:
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"路径超出小程序源码目录：{name}")
    return path


def report(code: str, path: Path, source: str, offset: int, message: str) -> None:
    line = source.count("\n", 0, offset) + 1
    print(f"[{code}] {path}:{line} {message}")


def lifecycle_bodies(source: str):
    """找出直接声明的生命周期函数区间，不追踪间接调用。"""
    for hook in ENTRY_HOOK.finditer(source):
        start = hook.end()
        depth = 1
        for brace in re.finditer(r"[{}]", source[start:]):
            depth += 1 if brace.group() == "{" else -1
            if depth == 0:
                yield hook.group(1), start, start + brace.start()
                break


def scan_script(path: Path) -> bool:
    """列出脚本里的调用候选，供页面状态检查判断是否需要沿请求追查。"""
    source = mask_text(path.read_text(encoding="utf-8-sig"), JS_TEXT)
    entry_has_network = False
    entry_calls: dict[str, tuple[int, set[str]]] = {}
    sync_entry_offsets = set()
    for hook, start, end in lifecycle_bodies(source):
        network = list(NETWORK.finditer(source, start, end))
        entry_has_network |= bool(network)
        if network:
            report("ENTRY_NETWORK", path, source, network[0].start(),
                   f"{hook} 包含 {len(network)} 处直接网络调用。核对首次进入的实际调用与首屏依赖。")
        awaited = list(re.finditer(r"\bawait\s+" + NETWORK_CALL, source[start:end]))
        if len(awaited) >= 2:
            report("ENTRY_AWAITS", path, source, start + awaited[0].start(),
                   f"{hook} 有 {len(awaited)} 处直接等待网络调用。核对是否同一路径串行、哪些结果影响首屏。")
        for call in SYNC_CACHE.finditer(source, start, end):
            sync_entry_offsets.add(call.start())
            report("ENTRY_SYNC_STORAGE", path, source, call.start(),
                   f"{hook} 有同步存储调用。核对缓存体积、读取频率和账号/业务维度隔离。")

        for call in re.finditer(r"\bthis\s*\.\s*([a-zA-Z_$][\w$]*)\s*\(", source[start:end]):
            name = call.group(1)
            if name != "setData":
                entry_calls.setdefault(name, (start + call.start(), set()))[1].add(hook)

    for name, (offset, hooks) in entry_calls.items():
        if {"onLoad", "onShow"} <= hooks:
            report("REPEATED_ENTRY_CALL", path, source, offset,
                   f"onLoad 和 onShow 都调用 this.{name}。核对初进是否重复请求、返回是否需要刷新。")
    for call in CACHE.finditer(source):
        if call.start() not in sync_entry_offsets:
            report("STORAGE_REFERENCE", path, source, call.start(),
                   "发现直接存储调用。核对用途、有效期、失效策略和切账号后的行为。")
    return entry_has_network


def scan_view(path: Path, mini_root: Path, entry_has_network: bool) -> None:
    """检查当前 WXML 的骨架标记和图片，组件内部由后续人工核查。"""
    source = mask_text(path.read_text(encoding="utf-8-sig"), re.compile(r"<!--[\s\S]*?-->"))
    skeleton = SKELETON.search(source)
    if skeleton:
        report("SKELETON_REFERENCE", path, source, skeleton.start(),
               "发现骨架相关标记。核对仅在无可见内容时显示，且占位、内容、空态和失败态能正确切换。")
    elif entry_has_network:
        report("FIRST_CONTENT_STATE", path, source, 0,
               "页面入口含直接网络调用。结合 WXML 与组件核对无缓存首屏、弱网失败和已有内容保留。")

    for match in IMAGE.finditer(source):
        tag = match.group()
        src = re.search(r"""\s+src\s*=\s*(["'])(.*?)\1""", tag, re.S)
        if not src:
            continue
        value = src.group(2)
        if re.search(r"\s+wx:for\s*=", tag) and not re.search(r"\s+lazy-load(?:\s|=|/?>)", tag):
            report("REPEATED_IMAGE", path, source, match.start(),
                   "循环图片未声明 lazy-load。定位首屏与屏外图片，测量后再决定屏外图片策略。")
        if "{{" in value or ":" in value or value.startswith("//"):
            continue
        asset = (mini_root / value.lstrip("/") if value.startswith("/") else path.parent / value).resolve()
        if asset.is_relative_to(mini_root) and asset.is_file() and asset.stat().st_size >= IMAGE_SIZE_HINT:
            report("LOCAL_IMAGE_SIZE", path, source, match.start(),
                   f"直接引用的本地图片为 {asset.stat().st_size / 1024:.0f} KiB，核对实际显示尺寸和打包归属。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_root", type=Path, help="含 project.config.json 的项目根目录")
    parser.add_argument("--page", action="append", default=[], metavar="ROUTE",
                        help="替换默认入口和底栏范围。可重复传入主包/分包路由")
    args = parser.parse_args(argv)
    validator = Validator(args.project_root)
    config = validator.read_json(validator.project_root / "project.config.json", "PROJECT_CONFIG", "环境准备")
    if config is None:
        parser.exit(2, "无法读取项目配置 project.config.json。\n")
    mini_root = validator.configured_path(validator.project_root, config.get("miniprogramRoot", "."))
    if mini_root is None or not mini_root.is_relative_to(validator.project_root):
        parser.exit(2, "miniprogramRoot 必须指向项目内的源码目录。\n")
    app = validator.read_json(mini_root / "app.json", "APP_CONFIG", "开发")
    if app is None:
        parser.exit(2, f"无法读取小程序配置 {mini_root / 'app.json'}。\n")
    routes, unknown = select_routes(app, args.page)
    if unknown or not routes:
        parser.exit(2, f"无法定位已注册页面：{', '.join(unknown) or '没有可选路由'}\n")

    print("L1 静态候选。仅检查所列页面与 app 入口的直接源码，需沿公共模块、组件和实际调用继续核查。")
    print("首开/复开耗时、实际网络请求、缓存命中与骨架屏体验须用开发者工具和真机验证。")
    try:
        # App startup can affect every selected route.
        for route in ["app", *routes]:
            print(f"\n页面范围：{route}" if route != "app" else "\n全局入口 app")
            scripts = [checked_path(mini_root, route + extension) for extension in SCRIPT_EXTENSIONS]
            script = next((candidate for candidate in scripts if candidate.is_file()), None)
            if script is None:
                raise ValueError(f"找不到 {route} 的 .js/.ts 源码")
            entry_has_network = scan_script(script)
            if route != "app":
                scan_view(checked_path(mini_root, route + ".wxml"), mini_root, entry_has_network)
    except (ValueError, OSError) as error:
        parser.exit(2, f"初查未完整执行：{error}\n")
    print("\n静态扫描完成。请按实际用户路径验证命中的候选与未覆盖的逻辑。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
