#!/usr/bin/env python3
"""render_design.py — 渲染 AI 设计稿为合规素材。

定位：
    版式、配色、构图、文案位置全部由 **AI 设计**（产出 SVG 或 HTML 设计稿）。
    本脚本只做确定性的事：比例校验、渲染、规格自检、编号与版本管理。

流程（先校验后落盘）：
    1. 校验设计稿声明的画布比例与目标一致（容差 1%），不符直接失败
    2. 用 chromium 渲染到目标尺寸（临时目录）；无 chromium 时 SVG 降级为纯 Python 渲染
    3. 按设备规格自检（比例/最小边/体积/疑似空白/透明背景）
    4. 通过后才分配版本号并写入 workspace；失败清理、不占版本号
    5. SVG 设计稿同时保留矢量源（.svg）

用法:
    python render_design.py --design 01-小迹.svg --device phone --asset-id portrait \
        --name 01-小迹 --workspace out
    python render_design.py --batch designs.json

designs.json:
    {"items": [{"design": "01.svg", "name": "01-小迹", "device": "phone",
                "asset_id": "portrait", "width": 1080, "height": 1920}]}

输出 stdout JSON；退出码 0=成功, 2=失败。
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
import versioning  # noqa: E402
import asset_check  # noqa: E402


def _canvas(device: str, asset_id: str, width: int | None, height: int | None):
    if width and height:
        return int(width), int(height)
    asset = spec.find_asset(device, asset_id)
    dims = asset.get("dimensions", [])
    if not dims:
        raise ValueError(f"{device}/{asset_id} 无画布尺寸定义，请显式传 --width/--height")
    return int(dims[0][0]), int(dims[0][1])


def _declared_canvas(design: Path):
    """解析设计稿声明的画布尺寸（SVG: viewBox/width/height；HTML: data-canvas）。"""
    text = design.read_text(encoding="utf-8", errors="replace")
    if design.suffix.lower() == ".svg":
        m = re.search(r'viewBox\s*=\s*["\']([^"\']+)["\']', text, re.I)
        if m:
            parts = re.split(r"[\s,]+", m.group(1).strip())
            if len(parts) == 4:
                try:
                    return int(round(float(parts[2]))), int(round(float(parts[3])))
                except ValueError:
                    pass
        w = re.search(r'<svg[^>]*\swidth\s*=\s*["\']?\s*([\d.]+)', text, re.I)
        h = re.search(r'<svg[^>]*\sheight\s*=\s*["\']?\s*([\d.]+)', text, re.I)
        if w and h:
            return int(float(w.group(1))), int(float(h.group(1)))
        return None

    m = re.search(r'data-canvas\s*=\s*["\'](\d+)\s*[x×]\s*(\d+)["\']', text, re.I)
    if not m:
        m = re.search(r'name\s*=\s*["\']canvas["\'][^>]*content\s*=\s*["\'](\d+)\s*[x×]\s*(\d+)["\']',
                      text, re.I)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None


def _check_canvas_ratio(design: Path, target_w: int, target_h: int) -> list[str]:
    declared = _declared_canvas(design)
    if not declared:
        if design.suffix.lower() == ".svg":
            return ["SVG 未声明 width/height/viewBox，跳过画布比例校验"]
        return ["HTML 未声明 data-canvas=\"WxH\"，跳过画布比例校验（建议声明）"]
    dw, dh = declared
    if not dw or not dh:
        return ["设计稿画布尺寸无效，跳过比例校验"]
    target = target_w / target_h
    got = dw / dh
    if abs(got - target) / target > 0.01:
        raise ValueError(
            f"设计稿画布 {dw}×{dh}（比例 {got:.3f}）与目标 {target_w}×{target_h}"
            f"（比例 {target:.3f}）不符，请按目标比例重做设计稿")
    return []


def _capture(browser, design: Path, out: Path, width: int, height: int) -> None:
    page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
    try:
        if design.suffix.lower() == ".svg":
            svg_text = design.read_text(encoding="utf-8")
            page.set_content(
                "<html><head><meta charset='utf-8'><style>"
                "html,body{margin:0;padding:0;overflow:hidden;background:transparent}"
                f"svg{{width:{width}px;height:{height}px;display:block}}"
                "</style></head><body>" + svg_text + "</body></html>",
                wait_until="load")
        else:
            page.goto(design.as_uri(), wait_until="load")
        page.wait_for_timeout(220)  # 等字体/内嵌图片稳定
        page.screenshot(path=str(out), omit_background=True)
    finally:
        page.close()


def _render_to(design: Path, out: Path, width: int, height: int,
               browser=None, allow_launch: bool = True):
    """返回 (engine, warnings)。chromium 失败且为 SVG 时降级为纯 Python 渲染。"""
    if browser is not None:
        try:
            _capture(browser, design, out, width, height)
            return "chromium", []
        except Exception as exc:  # noqa: BLE001
            err = exc
    elif allow_launch:
        try:
            from playwright.sync_api import sync_playwright
            import browser_util
            with sync_playwright() as p:
                b = browser_util.launch_chromium(p)
                try:
                    _capture(b, design, out, width, height)
                    return "chromium", []
                finally:
                    b.close()
        except Exception as exc:  # noqa: BLE001
            err = exc
    else:
        err = RuntimeError("chromium 不可用（批量模式未启动浏览器）")

    if design.suffix.lower() != ".svg":
        raise RuntimeError(f"chromium 渲染失败，且 HTML 设计稿无本地兜底：{err}")

    import svg_fallback
    img, warns = svg_fallback.render_svg(design.read_text(encoding="utf-8"), width, height)
    img.save(out, format="PNG")
    return "fallback", list(warns) + [f"chromium 不可用，已降级为纯 Python 渲染：{err}"]


def _render_one(design: str, device: str, asset_id: str, name: str, workspace: str,
                width: int | None, height: int | None, browser=None,
                allow_launch: bool = True) -> dict:
    name = versioning.sanitize_name(name)
    design_path = Path(design)
    if not design_path.exists():
        raise FileNotFoundError(f"设计稿不存在: {design}")
    canvas = _canvas(device, asset_id, width, height)
    ratio_warnings = _check_canvas_ratio(design_path, canvas[0], canvas[1])

    with tempfile.TemporaryDirectory(prefix="design-check-") as td:
        tmp_png = Path(td) / "render.png"
        engine, render_warnings = _render_to(design_path, tmp_png, canvas[0], canvas[1],
                                             browser=browser, allow_launch=allow_launch)
        selfcheck = asset_check.check_item(device, asset_id, str(tmp_png))
        result = {
            "name": name, "device": device, "asset_id": asset_id,
            "design": str(design_path.resolve()),
            "canvas": {"width": canvas[0], "height": canvas[1]},
            "engine": engine, "warnings": ratio_warnings + render_warnings,
            "version": None, "outputs": None, "selfcheck": selfcheck,
        }
        if not selfcheck["ok"]:
            result.update(status="fail", written=False,
                          error="设计稿渲染后未通过规格校验：" + "；".join(selfcheck["issues"]))
            return result

        is_svg = design_path.suffix.lower() == ".svg"
        exts = ["svg", "png"] if is_svg else ["html", "png"]
        alloc = versioning.allocate(workspace, name, exts)
        version = alloc["version"]
        png_out = Path(alloc["targets"]["png"])
        png_out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tmp_png, png_out)

        outputs = {"png": str(png_out)}
        produced = [str(png_out)]
        if is_svg:
            svg_out = Path(alloc["targets"]["svg"])
            shutil.copy2(design_path, svg_out)
            outputs["svg"] = str(svg_out)
            produced.append(str(svg_out))
        else:
            html_out = Path(alloc["targets"]["html"])
            shutil.copy2(design_path, html_out)
            outputs["html"] = str(html_out)
            produced.append(str(html_out))
            result["warnings"].append("HTML 设计稿不是矢量格式；如需矢量请提供 SVG 设计稿")
        versioning.register(workspace, name, version, produced)

        result.update(status="success", version=version, written=True, outputs=outputs,
                      selfcheck=asset_check.check_item(device, asset_id, str(png_out)))
        return result


def render_one(design: str, device: str, asset_id: str, name: str, workspace: str,
               width: int | None = None, height: int | None = None) -> dict:
    return _render_one(design, device, asset_id, name, workspace, width, height)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="render_design.py", description="渲染 AI 设计稿为合规素材")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--design", help="AI 设计的 SVG/HTML 设计稿")
    src.add_argument("--batch", help="批量清单 JSON")
    parser.add_argument("--device")
    parser.add_argument("--asset-id", dest="asset_id")
    parser.add_argument("--name")
    parser.add_argument("--workspace")
    parser.add_argument("--width", type=int, default=None)
    parser.add_argument("--height", type=int, default=None)
    args = parser.parse_args(argv)

    try:
        if args.design:
            if not (args.device and args.asset_id and args.name and args.workspace):
                print("ERROR: --design 需要 --device/--asset-id/--name/--workspace", file=sys.stderr)
                return 2
            result = render_one(args.design, args.device, args.asset_id, args.name,
                                args.workspace, args.width, args.height)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["status"] == "success" else 2

        data = json.loads(Path(args.batch).read_text(encoding="utf-8"))
        items = data.get("items", [])
        workspace = args.workspace or (items[0].get("workspace") if items else None)
        results = []

        # 批量：复用同一浏览器会话，串行渲染（1GB 沙箱禁止并发）
        browser = None
        try:
            from playwright.sync_api import sync_playwright
            import browser_util
            with sync_playwright() as p:
                try:
                    browser = browser_util.launch_chromium(p)
                except Exception:  # noqa: BLE001
                    browser = None
                for item in items:
                    results.append(_render_one(
                        item["design"], item["device"], item["asset_id"], item["name"],
                        item.get("workspace", workspace), item.get("width"), item.get("height"),
                        browser=browser, allow_launch=False))
        except ImportError:
            for item in items:
                results.append(_render_one(
                    item["design"], item["device"], item["asset_id"], item["name"],
                    item.get("workspace", workspace), item.get("width"), item.get("height"),
                    allow_launch=False))

        ok = all(r["status"] == "success" for r in results)
        print(json.dumps({"status": "success" if ok else "fail", "engine": "chromium" if browser else "fallback",
                          "items": results}, ensure_ascii=False, indent=2))
        return 0 if ok else 2
    except (spec.SpecError, FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 渲染失败: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())