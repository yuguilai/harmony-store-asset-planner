#!/usr/bin/env python3
"""gen_icon.py — 图标规格化与位图导出。

流程（先校验后落盘）：
    1. 规格化 SVG（正方形 viewBox）
    2. 渲染到**临时目录**
    3. 按图标规格自检（尺寸/格式/透明背景/疑似空白/不支持元素）
    4. 仅当自检通过才分配版本号并落盘；失败清理临时文件、不占用版本号

这样失败的产物不会残留在 workspace，也不会把版本号从 v1 抬到 v2。

用法:
    python gen_icon.py --svg design.svg --name 记账本 --workspace out --device phone
    python gen_icon.py --svg design.svg --name 记账本 --workspace out --device watch

输出 stdout JSON（含状态、版本、产物路径与自检结果）。
退出码: 0=成功, 1=渲染告警需人工确认（未落盘）, 2=自检失败/参数错误（未落盘）。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec  # noqa: E402
import svg_render  # noqa: E402
import versioning  # noqa: E402
import asset_check  # noqa: E402

SIZES = (1024, 216)


def _parse_length(value: str) -> float | None:
    if value is None:
        return None
    m = re.match(r'^\s*([0-9.]+)', value)
    return float(m.group(1)) if m else None


def normalize_svg(svg_text: str, target: int = 1024) -> tuple[str, float, float]:
    """把 SVG 规格化为正方形、指定尺寸的标准 SVG。返回 (文本, 宽, 高)。"""
    root = re.search(r'<svg\b[^>]*>', svg_text, re.I)
    if not root:
        raise ValueError("不是合法 SVG：缺少 <svg> 根元素")
    tag = root.group(0)

    def attr(name: str):
        m = re.search(rf'{name}\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        return m.group(1) if m else None

    vb = attr("viewBox")
    if vb:
        parts = re.split(r'[\s,]+', vb.strip())
        if len(parts) != 4:
            raise ValueError(f"viewBox 格式非法: {vb}")
        vw, vh = float(parts[2]), float(parts[3])
        view_box = " ".join(parts)
    else:
        w = _parse_length(attr("width"))
        h = _parse_length(attr("height"))
        if not (w and h):
            raise ValueError("SVG 既无 viewBox 也无 width/height，无法确定画布")
        vw, vh = w, h
        view_box = f"0 0 {w} {h}"

    if abs(vw - vh) > 0.01 * max(vw, vh):
        raise ValueError(f"图标必须为正方形，当前 viewBox 比例 {vw}:{vh}")

    new_tag = (f'<svg xmlns="http://www.w3.org/2000/svg" '
               f'xmlns:xlink="http://www.w3.org/1999/xlink" '
               f'viewBox="{view_box}" width="{target}" height="{target}">')
    return svg_text[:root.start()] + new_tag + svg_text[root.end():], vw, vh


def generate(svg_in: str, name: str, workspace: str, device: str) -> dict:
    name = versioning.sanitize_name(name)
    svg_path_in = Path(svg_in)
    if not svg_path_in.exists():
        raise FileNotFoundError(f"设计稿不存在: {svg_in}")
    text = svg_path_in.read_text(encoding="utf-8")
    normalized, _, _ = normalize_svg(text)

    icon_spec = spec.find_asset(device, "icon")
    transparent_required = icon_spec.get("transparent_required", False)

    render_engines: list[str] = []
    render_warnings: list[str] = []
    png_tmp: dict = {}

    # 先渲染到临时目录并自检，通过后才进入 workspace
    with tempfile.TemporaryDirectory(prefix="icon-check-") as td:
        tmp = Path(td)
        tmp_svg = tmp / "icon.svg"
        tmp_svg.write_text(normalized, encoding="utf-8")

        for size in SIZES:
            p = tmp / f"icon-{size}.png"
            res = svg_render.svg_to_png(str(tmp_svg), str(p), size, size, transparent=True)
            png_tmp[size] = p
            render_engines.append(res["engine"])
            render_warnings.extend(res["warnings"])

        selfcheck = asset_check.check_item(device, "icon", str(png_tmp[1024]))
        unsupported = [w for w in render_warnings if "不支持" in w]

        result = {
            "name": name, "device": device, "version": None,
            "transparent_required": transparent_required,
            "render_engine": sorted(set(render_engines)),
            "render_warnings": render_warnings,
            "selfcheck": selfcheck,
        }

        if unsupported:
            result.update(
                status="warning", written=False,
                error="渲染存在不支持的元素，已拒绝落盘；请改用基础图元或安装 chromium：" +
                      "；".join(unsupported))
            return result
        if not selfcheck["ok"]:
            result.update(
                status="fail", written=False,
                error="图标自检未通过，未写入 workspace：" + "；".join(selfcheck["issues"]))
            return result

        # 通过后才分配版本并落盘
        alloc = versioning.allocate(workspace, name, ["svg", "png"])
        version = alloc["version"]
        svg_out = Path(alloc["targets"]["svg"])
        svg_out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tmp_svg, svg_out)
        produced = [str(svg_out)]
        png_paths = {}
        for size in SIZES:
            final = svg_out.with_name(f"{name}-{version}-{size}.png")
            shutil.copy2(png_tmp[size], final)
            png_paths[size] = str(final)
            produced.append(str(final))
        versioning.register(workspace, name, version, produced)

        final_check = asset_check.check_item(device, "icon", png_paths[1024])
        result.update(status="success", version=version, svg=str(svg_out),
                      png={str(k): v for k, v in png_paths.items()},
                      selfcheck=final_check, written=True)
        return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="gen_icon.py", description="图标规格化与位图导出")
    parser.add_argument("--svg", required=True, help="模型产出的 SVG 设计稿")
    parser.add_argument("--name", required=True, help="产物名，如 记账本")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--device", required=True, help="phone/tablet/pc/watch")
    args = parser.parse_args(argv)

    try:
        result = generate(args.svg, args.name, args.workspace, args.device)
    except (spec.SpecError, FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 图标生成失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "success":
        return 0
    return 1 if result["status"] == "warning" else 2


if __name__ == "__main__":
    sys.exit(main())