#!/usr/bin/env python3
"""compose_showcase.py — 展示图合成（默认一图一截图）。

核心行为：
    - 默认 mode=per-screenshot：每张输入截图生成一张独立展示图（应用商店形态）
    - mode=collage：多图拼成一张（显式选择）
    - 画布尺寸按设备推荐规格（specs.json 的 dimensions[0]）
    - 版面策略：single / row / stack / grid / collage（按画布方向与截图方向选择）
    - --copy JSON：按序号（01、02…）绑定 title / subtitle / badge
    - 文本渲染：自动折行、字号自适应、对比度自适应、安全区
    - 缩放统一 LANCZOS；源图过小时给出告警
    - 中文字体探测（Windows / macOS / Linux）；有中文文本但无字体时**硬失败**，不产出乱码图
    - 同时输出 SVG 与 PNG（同一套布局参数）
    - 编号命名与版本迭代（旧版保留）

用法:
    # 一图一截图（推荐）
    python compose_showcase.py --inputs a.png,b.png,c.png --device phone --asset-id portrait \
        --name 主页 --names 小迹,看板,科普 --workspace out

    # 文案绑定
    python compose_showcase.py --inputs a.png,b.png --device phone --asset-id portrait \
        --name 主页 --copy copy.json --workspace out

    # 拼贴（显式）
    python compose_showcase.py --inputs a.png,b.png --device phone --asset-id landscape \
        --name 拼贴 --mode collage --strategy row --workspace out

输出 stdout JSON。
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec  # noqa: E402
import versioning  # noqa: E402

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:  # pragma: no cover
    Image = None


def _require_pillow():
    if Image is None:
        raise RuntimeError("缺少 Pillow，无法合成展示图")


def _has_cjk(text: str) -> bool:
    return bool(text) and re.search(r"[\u4e00-\u9fff\u3400-\u4dbf]", text) is not None


def dominant_color(img: "Image.Image") -> tuple:
    """取占比最高的主色（量化 8 色），避免 1×1 平均色导致的脏灰底。"""
    small = img.convert("RGB").resize((64, 64))
    quant = small.quantize(colors=8)
    palette = quant.getpalette() or []
    counts = quant.getcolors() or [(1, 0)]
    idx = max(counts)[1]
    return tuple(palette[idx * 3: idx * 3 + 3] or (128, 128, 128))


def _shift(color: tuple, factor: float) -> tuple:
    """factor>0 提亮，<0 加深。"""
    if factor >= 0:
        return tuple(min(255, int(v + (255 - v) * factor)) for v in color)
    return tuple(max(0, int(v * (1 + factor))) for v in color)


def make_background(w: int, h: int, base: tuple) -> "Image.Image":
    top, bottom = _shift(base, 0.15), _shift(base, -0.35)
    bg = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(bg)
    for y in range(h):
        t = y / max(1, h - 1)
        row = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line([(0, y), (w, y)], fill=row)
    return bg


def rounded(img: "Image.Image", radius: int) -> "Image.Image":
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, img.size[0] - 1, img.size[1] - 1],
                                           radius=radius, fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


CJK_FONT_CANDIDATES = [
    # Windows（优先粗体，标题更清晰）
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/simkai.ttf",
    "C:/Windows/Fonts/Deng.ttf",
    # macOS
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    # Linux
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
]


def find_cjk_font(explicit: str | None = None) -> str | None:
    """探测可用中文字体，找不到返回 None。"""
    if explicit and Path(explicit).exists():
        return explicit
    for candidate in CJK_FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    import glob
    for pattern in ("/usr/share/fonts/**/*CJK*.ttc", "/usr/share/fonts/**/*CJK*.otf",
                    "/usr/share/fonts/**/wqy*.tt*"):
        for found in glob.glob(pattern, recursive=True):
            return found
    return None


def load_font(size: int, explicit: str | None = None):
    path = find_cjk_font(explicit)
    if path:
        return ImageFont.truetype(path, size), path
    return ImageFont.load_default(), None


def _draw_centered_text(img: "Image.Image", text: str, y: int, font, fill, stroke_fill) -> None:
    draw = ImageDraw.Draw(img)
    try:
        width = draw.textlength(text, font=font)
    except Exception:  # noqa: BLE001
        width = len(text) * getattr(font, "size", 10)
    draw.text(((img.size[0] - width) / 2, y), text, font=font, fill=fill,
              stroke_width=1, stroke_fill=stroke_fill)


def plan_layout(canvas: tuple, shots: list, strategy: str, reserve_text: bool = False):
    """返回 (放置计划, 实际策略)。策略：single/row/stack/grid。"""
    cw, ch = canvas
    n = len(shots)
    portrait_shots = sum(1 for s in shots if s.height >= s.width)

    if strategy == "auto":
        if n == 1:
            strategy = "single"
        elif n <= 3:
            if cw >= ch:
                strategy = "row"
            elif portrait_shots * 2 > n:
                strategy = "grid"
            else:
                strategy = "stack"
        else:
            strategy = "grid"

    margin_x = int(cw * 0.05)
    margin_y = int(ch * 0.06)
    place = []

    if strategy == "single":
        shot = shots[0]
        ratio = 0.60 if reserve_text else 0.80
        th = int(ch * ratio)
        tw = int(th * shot.width / shot.height)
        if tw > int(cw * 0.86):
            tw = int(cw * 0.86)
            th = int(tw * shot.height / shot.width)
        y = int(ch * 0.05) if reserve_text else (ch - th) // 2
        place.append({"index": 0, "x": (cw - tw) // 2, "y": y, "w": tw, "h": th})
    elif strategy == "row":
        gap = int(cw * 0.04)
        total_w = cw - margin_x * 2
        cell_w = (total_w - gap * (n - 1)) // n
        for i, shot in enumerate(shots):
            th = int(ch * 0.72)
            tw = int(th * shot.width / shot.height)
            if tw > cell_w:
                tw = cell_w
                th = int(tw * shot.height / shot.width)
            x = margin_x + i * (cell_w + gap) + (cell_w - tw) // 2
            y = (ch - th) // 2
            place.append({"index": i, "x": x, "y": y, "w": tw, "h": th})
    elif strategy == "stack":
        gap = int(ch * 0.04)
        total_h = ch - margin_y * 2
        cell_h = (total_h - gap * (n - 1)) // n
        for i, shot in enumerate(shots):
            tw = int(cw * 0.8)
            th = int(tw * shot.height / shot.width)
            if th > cell_h:
                th = cell_h
                tw = int(th * shot.width / shot.height)
            x = (cw - tw) // 2
            y = margin_y + i * (cell_h + gap) + (cell_h - th) // 2
            place.append({"index": i, "x": x, "y": y, "w": tw, "h": th})
    else:  # grid（末行整行居中）
        cols = 2 if n <= 4 else 3
        rows = (n + cols - 1) // cols
        gap = int(cw * 0.03)
        cell_w = (cw - gap * (cols + 1)) // cols
        cell_h = (ch - gap * (rows + 1)) // rows
        for i, shot in enumerate(shots):
            r, c = divmod(i, cols)
            row_start = r * cols
            row_count = min(cols, n - row_start)
            row_width = row_count * cell_w + (row_count - 1) * gap
            row_x = (cw - row_width) // 2
            th = cell_h
            tw = int(th * shot.width / shot.height)
            if tw > cell_w:
                tw = cell_w
                th = int(tw * shot.height / shot.width)
            x = row_x + c * (cell_w + gap) + (cell_w - tw) // 2
            y = gap + r * (cell_h + gap) + (cell_h - th) // 2
            place.append({"index": i, "x": x, "y": y, "w": tw, "h": th})

    return place, strategy


def _prepare_shot(path: str):
    _require_pillow()
    img = Image.open(path).convert("RGB")
    if img.width == 0 or img.height == 0:
        raise ValueError(f"截图无效: {path}")
    return img


def _wrap_text(text: str, font, max_width: int) -> list[str]:
    dummy = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        test = cur + ch
        try:
            width = dummy.textlength(test, font=font)
        except Exception:  # noqa: BLE001
            width = len(test) * 10
        if width <= max_width or cur == "":
            cur = test
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def _luminance(color) -> float:
    r, g, b = color[:3]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _text_layout(canvas: tuple, texts: dict, font_path: str | None) -> dict | None:
    """计算文本块布局：折行、字号自适应、对比色、安全区。"""
    title = (texts.get("title") or "").strip()
    subtitle = (texts.get("subtitle") or "").strip()
    badge = (texts.get("badge") or "").strip()
    if not (title or subtitle or badge):
        return None

    cw, ch = canvas
    margin = int(cw * 0.06)
    max_w = cw - margin * 2
    bottom = ch - int(ch * 0.06)          # 底部安全区 6%

    size = max(36, ch // 20)
    min_size = max(22, ch // 44)
    while True:
        title_font, _ = load_font(size, font_path)
        sub_size = max(18, int(size * 0.5))
        sub_font, _ = load_font(sub_size, font_path)
        badge_size = max(16, int(size * 0.32))
        badge_font, _ = load_font(badge_size, font_path)
        title_lines = _wrap_text(title, title_font, max_w) if title else []
        sub_lines = _wrap_text(subtitle, sub_font, max_w) if subtitle else []
        line_h = int(size * 1.3)
        sub_line_h = int(sub_size * 1.35)
        badge_h = (badge_size + 14) if badge else 0
        total = len(title_lines) * line_h + len(sub_lines) * sub_line_h
        if badge:
            total += badge_h + int(size * 0.3)
        if total <= ch * 0.28 or size <= min_size:
            break
        size -= 2

    y = bottom - total
    rows = []
    badge_box = None
    if badge:
        bw = max(badge_size * (len(badge) + 2), int(badge_size * 3))
        badge_box = {"x": (cw - bw) // 2, "y": y, "w": bw, "h": badge_h,
                     "text": badge, "font_size": badge_size}
        y += badge_h + int(size * 0.3)
    for line in title_lines:
        rows.append({"text": line, "y": y, "font_size": size, "kind": "title"})
        y += line_h
    for line in sub_lines:
        rows.append({"text": line, "y": y, "font_size": sub_size, "kind": "subtitle"})
        y += sub_line_h

    # 背景亮度决定文字颜色（对比度自适应）
    sample = None
    return {"rows": rows, "badge": badge_box, "sample_y": int(ch * 0.72)}


def _draw_texts_png(canvas_img: "Image.Image", layout: dict, font_path: str | None) -> None:
    cw, ch = canvas_img.size
    draw = ImageDraw.Draw(canvas_img)
    band = canvas_img.crop((0, max(0, layout["sample_y"] - 20), cw, ch)).resize((1, 1))
    bg = band.getpixel((0, 0))
    light_bg = _luminance(bg) > 150
    color = (24, 24, 24) if light_bg else (255, 255, 255)
    stroke = (255, 255, 255) if light_bg else (0, 0, 0)

    badge = layout.get("badge")
    if badge:
        box = [badge["x"], badge["y"], badge["x"] + badge["w"], badge["y"] + badge["h"]]
        draw.rounded_rectangle(box, radius=badge["h"] // 2,
                               fill=(255, 255, 255, 230) if not light_bg else (24, 24, 24, 210))
        bfont, _ = load_font(badge["font_size"], font_path)
        bcolor = (24, 24, 24) if not light_bg else (255, 255, 255)
        bw = draw.textlength(badge["text"], font=bfont)
        draw.text(((cw - bw) / 2, badge["y"] + (badge["h"] - badge["font_size"]) // 2 - 2),
                  badge["text"], font=bfont, fill=bcolor)

    for row in layout["rows"]:
        font, _ = load_font(row["font_size"], font_path)
        width = draw.textlength(row["text"], font=font)
        draw.text(((cw - width) / 2, row["y"]), row["text"], font=font, fill=color,
                  stroke_width=1, stroke_fill=stroke)


def _texts_svg(canvas: tuple, layout: dict) -> list[str]:
    cw, ch = canvas
    parts = []
    badge = layout.get("badge")
    if badge:
        parts.append(f'<rect x="{badge["x"]}" y="{badge["y"]}" width="{badge["w"]}" '
                     f'height="{badge["h"]}" rx="{badge["h"] // 2}" fill="#ffffff" fill-opacity="0.9"/>')
        bx = badge["x"] + badge["w"] / 2
        by = badge["y"] + badge["h"] / 2
        parts.append(f'<text x="{bx}" y="{by}" text-anchor="middle" dominant-baseline="middle" '
                     f'font-size="{badge["font_size"]}" font-family="Noto Sans CJK SC, PingFang SC, '
                     f'Microsoft YaHei, sans-serif" fill="#1b1f24">{html.escape(badge["text"])}</text>')
    for row in layout["rows"]:
        baseline = row["y"] + int(row["font_size"] * 0.8)
        parts.append(f'<text x="{cw / 2}" y="{baseline}" text-anchor="middle" '
                     f'font-size="{row["font_size"]}" font-family="Noto Sans CJK SC, PingFang SC, '
                     f'Microsoft YaHei, WenQuanYi Micro Hei, sans-serif" fill="#ffffff" '
                     f'stroke="#000000" stroke-width="1">{html.escape(row["text"])}</text>')
    return parts


def compose_png(canvas: tuple, shots: list, place: list, frame: bool, texts: dict,
                font_path: str | None = None) -> "Image.Image":
    cw, ch = canvas
    base = dominant_color(shots[0])
    canvas_img = make_background(cw, ch, base)
    for p in place:
        shot = shots[p["index"]].resize((p["w"], p["h"]), Image.LANCZOS)
        card = rounded(shot, max(8, p["w"] // 40))
        shadow = Image.new("RGBA", (p["w"] + 40, p["h"] + 40), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle(
            [20, 20, 20 + p["w"], 20 + p["h"]], radius=max(8, p["w"] // 40), fill=(0, 0, 0, 90))
        shadow = shadow.filter(ImageFilter.GaussianBlur(12))
        canvas_img.paste(shadow, (p["x"] - 20, p["y"] - 20), shadow)
        if frame:
            border = Image.new("RGBA", (p["w"] + 8, p["h"] + 8), (255, 255, 255, 255))
            canvas_img.paste(border, (p["x"] - 4, p["y"] - 4), border)
        canvas_img.paste(card, (p["x"], p["y"]), card)
    layout = _text_layout(canvas, texts, font_path)
    if layout:
        _draw_texts_png(canvas_img, layout, font_path)
    return canvas_img


def compose_svg(canvas: tuple, shots: list, place: list, frame: bool, texts: dict) -> str:
    cw, ch = canvas
    base = dominant_color(shots[0])
    top, bottom = _shift(base, 0.15), _shift(base, -0.35)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{cw}" height="{ch}" viewBox="0 0 {cw} {ch}">',
        '<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">',
        f'<stop offset="0" stop-color="#{top[0]:02x}{top[1]:02x}{top[2]:02x}"/>',
        f'<stop offset="1" stop-color="#{bottom[0]:02x}{bottom[1]:02x}{bottom[2]:02x}"/>',
        '</linearGradient></defs>',
        f'<rect width="{cw}" height="{ch}" fill="url(#bg)"/>',
    ]
    for p in place:
        buf = io.BytesIO()
        shots[p["index"]].resize((p["w"], p["h"]), Image.LANCZOS).save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        if frame:
            parts.append(f'<rect x="{p["x"] - 6}" y="{p["y"] - 6}" width="{p["w"] + 12}" '
                         f'height="{p["h"] + 12}" rx="14" fill="#ffffff"/>')
        parts.append(f'<image x="{p["x"]}" y="{p["y"]}" width="{p["w"]}" height="{p["h"]}" '
                     f'xlink:href="data:image/png;base64,{b64}"/>')
    layout = _text_layout(canvas, texts, None)
    if layout:
        parts.extend(_texts_svg(canvas, layout))
    parts.append('</svg>')
    return "\n".join(parts)


def _ensure_font_for_text(texts: dict, font_path: str | None) -> str | None:
    """含中文文本但无中文字体时硬失败（不产出乱码）。"""
    joined = "".join(str(texts.get(k) or "") for k in ("title", "subtitle", "badge"))
    path = find_cjk_font(font_path)
    if _has_cjk(joined) and not path:
        raise RuntimeError(
            "未找到中文字体，无法安全渲染中文标题。请安装中文字体（Windows 通常为 "
            "C:/Windows/Fonts/msyh.ttc）或用 --font 指定 .ttc/.ttf 路径。")
    return path


def generate_one(input_path: str, device: str, asset_id: str, name: str, workspace: str,
                 frame: bool = True, texts: dict | None = None,
                 font_path: str | None = None) -> dict:
    _require_pillow()
    texts = texts or {}
    asset = spec.find_asset(device, asset_id)
    dims = asset.get("dimensions", [])
    if not dims:
        raise ValueError(f"{device}/{asset_id} 无画布尺寸定义")
    canvas = tuple(dims[0])

    shot = _prepare_shot(input_path)
    place, resolved = plan_layout(
        canvas, [shot], "single",
        reserve_text=bool(texts.get("title") or texts.get("subtitle") or texts.get("badge")))

    # 放大质量守卫
    warnings = []
    target_w = place[0]["w"]
    if shot.width < target_w * 0.75:
        warnings.append(
            f"源图宽度 {shot.width}px 小于目标 {target_w}px 的 75%，放大会发糊；建议提供更高分辨率截图")

    font_used = _ensure_font_for_text(texts, font_path)

    alloc = versioning.allocate(workspace, name, ["svg", "png"])
    version = alloc["version"]
    svg_path = Path(alloc["targets"]["svg"])
    png_path = Path(alloc["targets"]["png"])
    svg_path.parent.mkdir(parents=True, exist_ok=True)

    svg_path.write_text(compose_svg(canvas, [shot], place, frame, texts), encoding="utf-8")
    compose_png(canvas, [shot], place, frame, texts, font_path).save(png_path, format="PNG")
    versioning.register(workspace, name, version, [str(svg_path), str(png_path)])

    return {
        "name": name, "version": version, "device": device, "asset_id": asset_id,
        "canvas": {"width": canvas[0], "height": canvas[1]},
        "strategy": resolved, "inputs": [input_path], "place": place,
        "outputs": {"svg": str(svg_path), "png": str(png_path)},
        "font": font_used, "warnings": warnings,
    }


def _pick_texts(copy_map: dict, key_candidates: list[str], fallback: dict) -> dict:
    for key in key_candidates:
        if key and key in copy_map:
            merged = dict(fallback)
            merged.update({k: v for k, v in copy_map[key].items() if v})
            return merged
    return dict(fallback)


def generate(inputs, device, asset_id, name, workspace, mode="per-screenshot",
             names=None, strategy="auto", frame=True, title=None, subtitle=None,
             badge=None, copy_map=None, font_path=None) -> dict:
    _require_pillow()
    copy_map = copy_map or {}
    base_texts = {"title": title, "subtitle": subtitle, "badge": badge}

    if mode == "collage" or len(inputs) == 1:
        texts = _pick_texts(copy_map, ["collage", "default", "01", "1"], base_texts)
        _ensure_font_for_text(texts, font_path)
        canvas = tuple(spec.find_asset(device, asset_id).get("dimensions")[0])
        shots = [_prepare_shot(f) for f in inputs]
        place, resolved = plan_layout(canvas, shots, strategy)
        warnings = []
        for p in place:
            s = shots[p["index"]]
            if s.width < p["w"] * 0.75:
                warnings.append(
                    f"{Path(inputs[p['index']]).name}: 源图宽度 {s.width}px 小于目标 "
                    f"{p['w']}px 的 75%，可能模糊")
        alloc = versioning.allocate(workspace, name, ["svg", "png"])
        version = alloc["version"]
        svg_path = Path(alloc["targets"]["svg"])
        png_path = Path(alloc["targets"]["png"])
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(compose_svg(canvas, shots, place, frame, texts), encoding="utf-8")
        compose_png(canvas, shots, place, frame, texts, font_path).save(png_path, format="PNG")
        versioning.register(workspace, name, version, [str(svg_path), str(png_path)])
        return {
            "mode": "collage", "name": name, "version": version,
            "device": device, "asset_id": asset_id,
            "canvas": {"width": canvas[0], "height": canvas[1]},
            "strategy": resolved, "inputs": inputs, "place": place,
            "outputs": {"svg": str(svg_path), "png": str(png_path)},
            "font": find_cjk_font(font_path), "warnings": warnings,
        }

    items = []
    for idx, input_path in enumerate(inputs):
        seq = f"{idx + 1:02d}"
        item_name = names[idx] if names and idx < len(names) else f"{seq}-{name}"
        texts = _pick_texts(copy_map, [seq, str(idx + 1), item_name, "default"], base_texts)
        item = generate_one(input_path, device, asset_id, item_name, workspace,
                            frame=frame, texts=texts, font_path=font_path)
        items.append(item)
    return {"mode": "per-screenshot", "count": len(items), "items": items}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="compose_showcase.py",
                                     description="展示图合成（默认一图一截图）")
    parser.add_argument("--inputs", required=True, help="逗号分隔的截图路径")
    parser.add_argument("--device", required=True)
    parser.add_argument("--asset-id", required=True, dest="asset_id")
    parser.add_argument("--name", required=True)
    parser.add_argument("--names", default="", help="逗号分隔，每张截图对应的名称（可选）")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--mode", default="per-screenshot",
                        choices=["per-screenshot", "collage"])
    parser.add_argument("--strategy", default="auto",
                        choices=["auto", "single", "row", "stack", "grid"])
    parser.add_argument("--copy", default=None, help="文案 JSON（按 01/02 绑定 title/subtitle/badge）")
    parser.add_argument("--title", default=None)
    parser.add_argument("--subtitle", default=None)
    parser.add_argument("--badge", default=None)
    parser.add_argument("--font", default=None, help="中文字体文件路径（可选）")
    parser.add_argument("--no-frame", action="store_true")
    args = parser.parse_args(argv)

    inputs = [p.strip() for p in args.inputs.split(",") if p.strip()]
    if not inputs:
        print("ERROR: 未提供截图", file=sys.stderr)
        return 2
    for f in inputs:
        if not Path(f).exists():
            print(f"ERROR: 截图不存在: {f}", file=sys.stderr)
            return 2

    copy_map = {}
    if args.copy:
        path = Path(args.copy)
        if not path.exists():
            print(f"ERROR: 文案文件不存在: {path}", file=sys.stderr)
            return 2
        with open(path, "r", encoding="utf-8") as fh:
            copy_map = json.load(fh)

    names = [n.strip() for n in args.names.split(",") if n.strip()] or None

    try:
        result = generate(inputs, args.device, args.asset_id, args.name, args.workspace,
                          mode=args.mode, names=names, strategy=args.strategy,
                          frame=not args.no_frame, title=args.title, subtitle=args.subtitle,
                          badge=args.badge, copy_map=copy_map, font_path=args.font)
    except (spec.SpecError, FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 合成失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())