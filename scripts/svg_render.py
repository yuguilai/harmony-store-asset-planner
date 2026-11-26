#!/usr/bin/env python3
"""svg_render.py — SVG 转位图（本地渲染，双引擎）。

引擎选择：
    chromium  —— playwright + 无头 chromium，保真度最高（推荐）
    fallback  —— 纯 Python（Pillow）SVG 子集渲染，不依赖 chromium
    auto      —— 优先 chromium，失败/不可用时自动降级为 fallback

两条路径均纯离线，不发起任何网络请求。

运行时要求：两种引擎至少具备其一。
    - chromium 引擎：playwright + chromium
    - fallback 引擎：Pillow（无需浏览器，但仅支持 SVG 基础子集）

用法:
    python svg_render.py --svg icon.svg --out icon.png --width 1024 --height 1024
    python svg_render.py --svg icon.svg --out icon.png --width 216 --height 216 --engine fallback
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _render_chromium(svg, out, width, height, transparent):
    from playwright.sync_api import sync_playwright
    import browser_util
    with sync_playwright() as p:
        browser = browser_util.launch_chromium(p)
        try:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.goto(svg.as_uri())
            page.screenshot(path=str(out), omit_background=transparent)
        finally:
            browser.close()


def _render_fallback(svg, out, width, height, transparent):
    import svg_fallback
    text = svg.read_text(encoding="utf-8")
    img, warnings = svg_fallback.render_svg(text, width, height)
    if not transparent:
        from PIL import Image
        bg = Image.new("RGB", (width, height), (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        bg.save(out, format="PNG")
    else:
        img.save(out, format="PNG")
    return warnings


def svg_to_png(svg_path: str, png_path: str, width: int, height: int,
               transparent: bool = True, engine: str = "auto") -> dict:
    """将 SVG 渲染为指定尺寸 PNG。返回 {out, engine, warnings}。"""
    svg = Path(svg_path).resolve()
    if not svg.exists():
        raise FileNotFoundError(f"SVG 不存在: {svg}")
    out = Path(png_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    chromium_error = None
    if engine in ("auto", "chromium"):
        try:
            _render_chromium(svg, out, width, height, transparent)
            return {"out": str(out), "engine": "chromium", "warnings": []}
        except Exception as exc:  # noqa: BLE001
            chromium_error = exc
            if engine == "chromium":
                raise RuntimeError(f"chromium 引擎渲染失败: {exc}") from exc

    # 降级：纯 Python 子集渲染
    try:
        warnings = _render_fallback(svg, out, width, height, transparent)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"SVG 渲染失败（chromium: {chromium_error}；fallback: {exc}）") from exc
    if chromium_error is not None:
        warnings = list(warnings) + [f"chromium 引擎不可用，已降级为 fallback：{chromium_error}"]
    return {"out": str(out), "engine": "fallback", "warnings": warnings}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="svg_render.py", description="SVG 转位图（双引擎）")
    parser.add_argument("--svg", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--height", type=int, required=True)
    parser.add_argument("--opaque", action="store_true", help="不保留透明背景")
    parser.add_argument("--engine", default="auto", choices=["auto", "chromium", "fallback"])
    args = parser.parse_args(argv)

    try:
        result = svg_to_png(args.svg, args.out, args.width, args.height,
                            transparent=not args.opaque, engine=args.engine)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 渲染失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({"status": "success", "width": args.width, "height": args.height, **result},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())