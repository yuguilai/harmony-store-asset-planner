#!/usr/bin/env python3
"""compose_poster.py — 宣传海报生成（独立可选模块）。

复用展示图的合成能力，只是画布尺寸与版式不同：主图 + 标题 + 副标题。
默认提供竖版 / 方版 / 横版三种预设尺寸，也支持用户自定义宽高。
同样支持编号命名与版本迭代。

用法:
    python compose_poster.py --inputs a.png --preset portrait --name 宣传海报 \
        --title "随手记账" --subtitle "每一笔都清清楚楚" --workspace out
    python compose_poster.py --inputs a.png --width 1080 --height 1920 \
        --name 宣传海报 --workspace out

输出 stdout JSON。
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec  # noqa: E402
import versioning  # noqa: E402
from compose_showcase import (  # noqa: E402
    dominant_color, make_background, rounded, _shift,
    find_cjk_font, load_font, _draw_centered_text,
)

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:  # pragma: no cover
    Image = None


def _plan(canvas: tuple, shot) -> dict:
    cw, ch = canvas
    tw = int(cw * 0.62)
    th = int(tw * shot.height / shot.width)
    max_h = int(ch * 0.54)
    if th > max_h:
        th = max_h
        tw = int(th * shot.width / shot.height)
    return {"x": (cw - tw) // 2, "y": int(ch * 0.12), "w": tw, "h": th}


def _compose_png(canvas, shot, title, subtitle, frame, font_path):
    cw, ch = canvas
    base = dominant_color(shot)
    img = make_background(cw, ch, base)
    p = _plan(canvas, shot)
    resized = shot.resize((p["w"], p["h"]))
    card = rounded(resized, max(10, p["w"] // 32))
    shadow = Image.new("RGBA", (p["w"] + 60, p["h"] + 60), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([30, 30, 30 + p["w"], 30 + p["h"]],
                                             radius=max(10, p["w"] // 32), fill=(0, 0, 0, 110))
    shadow = shadow.filter(ImageFilter.GaussianBlur(16))
    img.paste(shadow, (p["x"] - 30, p["y"] - 30), shadow)
    if frame:
        border = Image.new("RGBA", (p["w"] + 10, p["h"] + 10), (255, 255, 255, 255))
        img.paste(border, (p["x"] - 5, p["y"] - 5), border)
    img.paste(card, (p["x"], p["y"]), card)

    if title:
        font, _ = load_font(max(36, ch // 14), font_path)
        _draw_centered_text(img, title, int(ch * 0.72), font, (255, 255, 255), (0, 0, 0))
    if subtitle:
        font, _ = load_font(max(20, ch // 30), font_path)
        _draw_centered_text(img, subtitle, int(ch * 0.80), font, (238, 238, 238), (0, 0, 0))
    return img


def _compose_svg(canvas, shot, title, subtitle, frame):
    cw, ch = canvas
    base = dominant_color(shot)
    top, bottom = _shift(base, 0.15), _shift(base, -0.35)
    p = _plan(canvas, shot)
    buf = io.BytesIO()
    shot.resize((p["w"], p["h"])).save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{cw}" height="{ch}" viewBox="0 0 {cw} {ch}">',
        '<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">',
        f'<stop offset="0" stop-color="#{top[0]:02x}{top[1]:02x}{top[2]:02x}"/>',
        f'<stop offset="1" stop-color="#{bottom[0]:02x}{bottom[1]:02x}{bottom[2]:02x}"/>',
        '</linearGradient></defs>',
        f'<rect width="{cw}" height="{ch}" fill="url(#bg)"/>',
    ]
    if frame:
        parts.append(f'<rect x="{p["x"] - 6}" y="{p["y"] - 6}" width="{p["w"] + 12}" '
                     f'height="{p["h"] + 12}" rx="16" fill="#ffffff"/>')
    parts.append(f'<image x="{p["x"]}" y="{p["y"]}" width="{p["w"]}" height="{p["h"]}" '
                 f'xlink:href="data:image/png;base64,{b64}"/>')
    ff = "Noto Sans CJK SC, WenQuanYi Micro Hei, sans-serif"
    if title:
        parts.append(f'<text x="{cw / 2}" y="{int(ch * 0.74)}" text-anchor="middle" '
                     f'font-size="{max(36, ch // 14)}" font-family="{ff}" fill="#ffffff" '
                     f'stroke="#000000" stroke-width="1">{html.escape(title)}</text>')
    if subtitle:
        parts.append(f'<text x="{cw / 2}" y="{int(ch * 0.82)}" text-anchor="middle" '
                     f'font-size="{max(20, ch // 30)}" font-family="{ff}" fill="#eeeeee">'
                     f'{html.escape(subtitle)}</text>')
    parts.append('</svg>')
    return "\n".join(parts)


def generate(inputs, name, workspace, preset=None, width=None, height=None,
             title=None, subtitle=None, frame=True, font_path=None) -> dict:
    if Image is None:
        raise RuntimeError("缺少 Pillow，无法生成海报")

    if width and height:
        canvas = (int(width), int(height))
    else:
        presets = {p["id"]: p for p in spec.get_poster_presets()}
        chosen = preset or "portrait"
        if chosen not in presets:
            raise ValueError(f"未知海报预设 '{chosen}'，可选: {', '.join(presets)}")
        canvas = (presets[chosen]["width"], presets[chosen]["height"])

    shot = Image.open(inputs[0]).convert("RGB")
    alloc = versioning.allocate(workspace, name, ["svg", "png"])
    version = alloc["version"]
    svg_path = Path(alloc["targets"]["svg"])
    png_path = Path(alloc["targets"]["png"])
    svg_path.parent.mkdir(parents=True, exist_ok=True)

    svg_path.write_text(_compose_svg(canvas, shot, title, subtitle, frame), encoding="utf-8")
    _compose_png(canvas, shot, title, subtitle, frame, font_path).save(png_path, format="PNG")
    versioning.register(workspace, name, version, [str(svg_path), str(png_path)])

    font_warning = None
    if (title or subtitle) and not find_cjk_font(font_path):
        font_warning = "未找到中文字体，文字已降级渲染；可用 --font 指定字体文件"

    return {"name": name, "version": version, "canvas": {"width": canvas[0], "height": canvas[1]},
            "outputs": {"svg": str(svg_path), "png": str(png_path)},
            "font": find_cjk_font(font_path), "font_warning": font_warning}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="compose_poster.py", description="宣传海报生成")
    parser.add_argument("--inputs", required=True, help="主图路径（逗号分隔，取第一张）")
    parser.add_argument("--name", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--preset", default=None, choices=["portrait", "square", "landscape"])
    parser.add_argument("--width", type=int, default=None)
    parser.add_argument("--height", type=int, default=None)
    parser.add_argument("--title", default=None)
    parser.add_argument("--subtitle", default=None)
    parser.add_argument("--no-frame", action="store_true")
    parser.add_argument("--font", default=None)
    args = parser.parse_args(argv)

    inputs = [p.strip() for p in args.inputs.split(",") if p.strip()]
    if not inputs or not Path(inputs[0]).exists():
        print(f"ERROR: 主图不存在: {inputs[:1]}", file=sys.stderr)
        return 2

    try:
        result = generate(inputs, args.name, args.workspace, preset=args.preset,
                          width=args.width, height=args.height, title=args.title,
                          subtitle=args.subtitle, frame=not args.no_frame, font_path=args.font)
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 海报生成失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())