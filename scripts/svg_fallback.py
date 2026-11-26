#!/usr/bin/env python3
"""svg_fallback.py — 纯 Python（Pillow）SVG 子集渲染器。

用途：当目标环境没有 playwright/chromium 时，作为 SVG→位图的**离线兜底**。
它是"子集"渲染器，不是完整 SVG 引擎，因此会如实报告不支持的元素。

支持：
    元素：rect(含 rx/ry，支持 linearGradient 填充)、circle、ellipse、line、
          polygon、polyline、path(M/L/H/V/C/Q/Z)、text(中文字体)
    属性：fill、stroke、stroke-width、opacity、fill-opacity、transform(translate/scale)、
          text-anchor、font-size
不平整支持（会记入 warnings）：
    text 若系统无中文字体 → 跳过；渐变仅对 rect 完整填充，其他形状用首色近似；
    径向渐变、image、clipPath、mask、filter、path 的 S/T/A 命令不支持

作为库使用：
    from svg_fallback import render_svg
    img, warnings = render_svg(svg_text, 1024, 1024)

CLI:
    python svg_fallback.py --svg a.svg --out a.png --width 512 --height 512
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover
    Image = None

NAMED_COLORS = {
    "black": (0, 0, 0, 255), "white": (255, 255, 255, 255), "red": (255, 0, 0, 255),
    "green": (0, 128, 0, 255), "blue": (0, 0, 255, 255), "gray": (128, 128, 128, 255),
    "grey": (128, 128, 128, 255), "yellow": (255, 255, 0, 255), "orange": (255, 165, 0, 255),
}

FONT_CANDIDATES = [
    "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]

NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
PATH_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|" + NUM)


def parse_color(value):
    if value is None:
        return None
    v = value.strip().lower()
    if v in ("none", "transparent", ""):
        return None
    if v.startswith("#"):
        h = v[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) >= 6:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            a = int(h[6:8], 16) if len(h) == 8 else 255
            return (r, g, b, a)
        return None
    m = re.match(r"rgba?\(([^)]+)\)", v)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        try:
            r, g, b = (int(float(parts[i])) for i in range(3))
            a = int(float(parts[3]) * 255) if len(parts) > 3 else 255
            return (r, g, b, a)
        except (ValueError, IndexError):
            return None
    return NAMED_COLORS.get(v)


def _apply_alpha(color, opacity):
    if color is None:
        return None
    return (color[0], color[1], color[2], int(color[3] * opacity))


def _grad_ref(value):
    if not value:
        return None
    m = re.match(r"url\(\s*#([^)\s]+)\s*\)", value.strip())
    return m.group(1) if m else None


def _grad_unit(value, default):
    if value is None:
        return default
    v = value.strip()
    try:
        return float(v[:-1]) / 100 if v.endswith("%") else float(v)
    except ValueError:
        return default


def _interp_stops(stops, t):
    if t <= stops[0][0]:
        return stops[0][1]
    if t >= stops[-1][0]:
        return stops[-1][1]
    for (o1, c1), (o2, c2) in zip(stops, stops[1:]):
        if o1 <= t <= o2:
            f = (t - o1) / (o2 - o1) if o2 > o1 else 0.0
            return tuple(int(c1[k] + (c2[k] - c1[k]) * f) for k in range(4))
    return stops[-1][1]


def _collect_gradients(root):
    grads = {}
    for el in root.iter():
        if el.tag.split("}")[-1] != "linearGradient":
            continue
        gid = el.get("id")
        if not gid:
            continue
        stops = []
        for stop in el:
            if stop.tag.split("}")[-1] != "stop":
                continue
            off = stop.get("offset", "0")
            try:
                off = float(off[:-1]) / 100 if off.endswith("%") else float(off)
            except ValueError:
                off = 0.0
            color = parse_color(stop.get("stop-color", "#000000"))
            if color is None:
                continue
            try:
                op = float(stop.get("stop-opacity", "1"))
            except ValueError:
                op = 1.0
            stops.append((max(0.0, min(1.0, off)), _apply_alpha(color, op)))
        if stops:
            stops.sort(key=lambda x: x[0])
            grads[gid] = {
                "stops": stops,
                "x1": _grad_unit(el.get("x1"), 0.0), "y1": _grad_unit(el.get("y1"), 0.0),
                "x2": _grad_unit(el.get("x2"), 1.0), "y2": _grad_unit(el.get("y2"), 0.0),
            }
    return grads


def _gradient_layer(w, h, grad):
    ax, ay = grad["x1"], grad["y1"]
    bx, by = grad["x2"], grad["y2"]
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy or 1.0
    gw, gh = min(64, max(2, w)), min(64, max(2, h))
    layer = Image.new("RGBA", (gw, gh))
    px = layer.load()
    for j in range(gh):
        v = j / (gh - 1)
        for i in range(gw):
            u = i / (gw - 1)
            t = ((u - ax) * dx + (v - ay) * dy) / denom
            px[i, j] = _interp_stops(grad["stops"], max(0.0, min(1.0, t)))
    if (gw, gh) != (w, h):
        layer = layer.resize((w, h), Image.BILINEAR)
    return layer


def _paste_gradient_rect(img, box, radius, grad):
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    layer = _gradient_layer(w, h, grad)
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    if radius > 0:
        md.rounded_rectangle([0, 0, w - 1, h - 1], radius=int(radius), fill=255)
    else:
        md.rectangle([0, 0, w - 1, h - 1], fill=255)
    img.paste(layer, (x0, y0), mask)


def _find_font():
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def _load_font(size):
    from PIL import ImageFont
    path = _find_font()
    if path:
        try:
            return ImageFont.truetype(path, max(1, int(size)))
        except OSError:
            pass
    return ImageFont.load_default()


def parse_transform(value):
    tx = ty = 0.0
    sx = sy = 1.0
    if not value:
        return tx, ty, sx, sy
    for name, args in re.findall(r"(translate|scale|matrix)\s*\(([^)]*)\)", value):
        nums = [float(n) for n in re.findall(NUM, args)]
        if name == "translate" and nums:
            tx += nums[0]
            ty += nums[1] if len(nums) > 1 else 0
        elif name == "scale" and nums:
            sx *= nums[0]
            sy *= nums[1] if len(nums) > 1 else nums[0]
    return tx, ty, sx, sy


def _bezier(p0, p1, p2, p3, steps=16):
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1 - t
        x = mt ** 3 * p0[0] + 3 * mt ** 2 * t * p1[0] + 3 * mt * t ** 2 * p2[0] + t ** 3 * p3[0]
        y = mt ** 3 * p0[1] + 3 * mt ** 2 * t * p1[1] + 3 * mt * t ** 2 * p2[1] + t ** 3 * p3[1]
        pts.append((x, y))
    return pts


def parse_path(d, warnings):
    """返回 [(points, closed), ...]，坐标为 viewBox 坐标。"""
    tokens = PATH_TOKEN.findall(d)
    subpaths = []
    pts = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    cmd = None
    i = 0

    def num():
        nonlocal i
        val = float(tokens[i])
        i += 1
        return val

    while i < len(tokens):
        tok = tokens[i]
        if re.match(r"[A-Za-z]$", tok):
            cmd = tok
            i += 1
        if cmd is None:
            i += 1
            continue
        rel = cmd.islower()
        c = cmd.upper()

        if c == "M":
            x, y = num(), num()
            if rel:
                x, y = cur[0] + x, cur[1] + y
            if pts:
                subpaths.append((pts, False))
            pts = [(x, y)]
            cur = (x, y)
            start = (x, y)
            cmd = "l" if rel else "L"
        elif c == "L":
            x, y = num(), num()
            if rel:
                x, y = cur[0] + x, cur[1] + y
            pts.append((x, y))
            cur = (x, y)
        elif c == "H":
            x = num()
            x = cur[0] + x if rel else x
            pts.append((x, cur[1]))
            cur = (x, cur[1])
        elif c == "V":
            y = num()
            y = cur[1] + y if rel else y
            pts.append((cur[0], y))
            cur = (cur[0], y)
        elif c == "C":
            x1, y1, x2, y2, x, y = (num() for _ in range(6))
            if rel:
                x1, y1, x2, y2, x, y = (cur[0] + x1, cur[1] + y1, cur[0] + x2, cur[1] + y2, cur[0] + x, cur[1] + y)
            pts.extend(_bezier(cur, (x1, y1), (x2, y2), (x, y)))
            cur = (x, y)
        elif c == "Q":
            x1, y1, x, y = (num() for _ in range(4))
            if rel:
                x1, y1, x, y = (cur[0] + x1, cur[1] + y1, cur[0] + x, cur[1] + y)
            c1 = (cur[0] + 2 / 3 * (x1 - cur[0]), cur[1] + 2 / 3 * (y1 - cur[1]))
            c2 = (x + 2 / 3 * (x1 - x), y + 2 / 3 * (y1 - y))
            pts.extend(_bezier(cur, c1, c2, (x, y)))
            cur = (x, y)
        elif c == "Z":
            if pts:
                pts.append(start)
                subpaths.append((pts, True))
                pts = []
            cur = start
        elif c in ("S", "T", "A"):
            warnings.append(f"path 命令 '{cmd}' 暂不支持，已跳过对应参数")
            i += {"S": 4, "T": 2, "A": 7}[c]
        else:
            i += 1

    if pts:
        subpaths.append((pts, False))
    return subpaths


def _len_attr(el, name, default=0.0):
    v = el.get(name)
    if not v:
        return default
    m = re.match(NUM, v)
    return float(m.group(0)) if m else default


def render_svg(svg_text: str, width: int, height: int):
    """渲染 SVG 子集到 RGBA 图像。返回 (PIL.Image, warnings)。"""
    if Image is None:
        raise RuntimeError("缺少 Pillow，无法进行 SVG 兜底渲染")
    warnings: list[str] = []
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise ValueError(f"SVG 解析失败: {exc}") from exc

    vb = root.get("viewBox")
    if vb:
        parts = [float(x) for x in re.split(r"[\s,]+", vb.strip())]
        vx, vy = (parts[0], parts[1]) if len(parts) == 4 else (0.0, 0.0)
        vw, vh = (parts[2], parts[3]) if len(parts) == 4 else (width, height)
    else:
        vx, vy = 0.0, 0.0
        vw = float(re.match(NUM, root.get("width", "0")).group(0)) if root.get("width") else width
        vh = float(re.match(NUM, root.get("height", "0")).group(0)) if root.get("height") else height
    if vw <= 0 or vh <= 0:
        vw, vh = float(width), float(height)

    sx = width / vw
    sy = height / vh
    grads = _collect_gradients(root)

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 不绘制/不支持的元素（defs 内的渐变已单独收集）
    skip = {"defs", "symbol", "image", "radialGradient", "clipPath", "mask",
            "filter", "style", "use", "title", "desc"}

    def tx_point(p):
        return ((p[0] - vx) * sx, (p[1] - vy) * sy)

    def walk(el):
        for child in el:
            tag = child.tag.split("}")[-1]
            if tag in skip:
                if tag in ("image", "radialGradient", "clipPath", "mask", "filter"):
                    warnings.append(f"不支持的元素 <{tag}>，已跳过")
                continue
            ttx, tty, tsx, tsy = parse_transform(child.get("transform"))

            def T(p):
                return ((p[0] * tsx + ttx), (p[1] * tsy + tty))

            fill_ref = _grad_ref(child.get("fill"))
            fill = parse_color(child.get("fill"))
            stroke = parse_color(child.get("stroke"))
            try:
                opacity = float(child.get("opacity", "1"))
                fill_op = float(child.get("fill-opacity", "1"))
                stroke_op = float(child.get("stroke-opacity", "1"))
            except ValueError:
                opacity = fill_op = stroke_op = 1.0
            fill = _apply_alpha(fill, opacity * fill_op)
            stroke = _apply_alpha(stroke, opacity * stroke_op)
            sw = _len_attr(child, "stroke-width", 1.0) * sx

            def pts_px(plist):
                return [tx_point(T(p)) for p in plist]

            if tag == "rect":
                x, y = _len_attr(child, "x"), _len_attr(child, "y")
                w, h = _len_attr(child, "width"), _len_attr(child, "height")
                rx = _len_attr(child, "rx") or _len_attr(child, "ry")
                x0, y0 = tx_point(T((x, y)))
                x1, y1 = tx_point(T((x + w, y + h)))
                box = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
                r = rx * sx
                grad = grads.get(fill_ref) if fill_ref else None
                if grad:
                    _paste_gradient_rect(img, box, r, grad)
                    if stroke:
                        if r > 0:
                            draw.rounded_rectangle(box, radius=r, outline=stroke,
                                                   width=max(1, int(sw)))
                        else:
                            draw.rectangle(box, outline=stroke, width=max(1, int(sw)))
                elif r > 0:
                    draw.rounded_rectangle(box, radius=r, fill=fill,
                                           outline=stroke, width=max(1, int(sw)) if stroke else 0)
                else:
                    draw.rectangle(box, fill=fill,
                                   outline=stroke, width=max(1, int(sw)) if stroke else 0)
            elif tag in ("circle", "ellipse"):
                if fill_ref:
                    grad = grads.get(fill_ref)
                    if grad:
                        warnings.append("渐变仅对 rect 完整支持，其他形状使用首色近似")
                        fill = grad["stops"][0][1]
                if tag == "circle":
                    cx, cy, r = _len_attr(child, "cx"), _len_attr(child, "cy"), _len_attr(child, "r")
                    rx, ry = r, r
                else:
                    cx, cy = _len_attr(child, "cx"), _len_attr(child, "cy")
                    rx, ry = _len_attr(child, "rx"), _len_attr(child, "ry")
                x0, y0 = tx_point(T((cx - rx, cy - ry)))
                x1, y1 = tx_point(T((cx + rx, cy + ry)))
                draw.ellipse([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)],
                             fill=fill, outline=stroke, width=max(1, int(sw)) if stroke else 0)
            elif tag in ("polygon", "polyline"):
                nums = [float(n) for n in re.findall(NUM, child.get("points", ""))]
                plist = list(zip(nums[0::2], nums[1::2]))
                if len(plist) >= 2:
                    pxp = pts_px(plist)
                    if tag == "polygon":
                        draw.polygon(pxp, fill=fill, outline=stroke)
                    else:
                        draw.line(pxp, fill=stroke or fill, width=max(1, int(sw)))
            elif tag == "line":
                p0 = tx_point(T((_len_attr(child, "x1"), _len_attr(child, "y1"))))
                p1 = tx_point(T((_len_attr(child, "x2"), _len_attr(child, "y2"))))
                draw.line([p0, p1], fill=stroke or fill, width=max(1, int(sw)))
            elif tag == "path":
                if fill_ref:
                    grad = grads.get(fill_ref)
                    if grad:
                        warnings.append("渐变仅对 rect 完整支持，其他形状使用首色近似")
                        fill = grad["stops"][0][1]
                for plist, closed in parse_path(child.get("d", ""), warnings):
                    if len(plist) < 2:
                        continue
                    pxp = pts_px(plist)
                    if closed and fill is not None:
                        draw.polygon(pxp, fill=fill, outline=stroke)
                    else:
                        draw.line(pxp, fill=stroke or fill, width=max(1, int(sw)))
                        if fill is not None and len(pxp) >= 3:
                            draw.polygon(pxp, fill=fill)
            elif tag == "text":
                content = "".join(child.itertext()).strip()
                if not content:
                    continue
                x, y = _len_attr(child, "x"), _len_attr(child, "y")
                fs = max(1.0, _len_attr(child, "font-size", 16.0) * sx)
                fill_color = parse_color(child.get("fill"))
                if fill_ref and not fill_color:
                    grad = grads.get(fill_ref)
                    if grad:
                        warnings.append("渐变文字暂不支持，使用首色近似")
                        fill_color = grad["stops"][0][1]
                fill_color = fill_color or (0, 0, 0, 255)
                anchor = child.get("text-anchor", "start")
                px, py = tx_point(T((x, y)))
                if _find_font() is None:
                    warnings.append("不支持的元素 <text>（系统无中文字体），已跳过")
                    continue
                font = _load_font(fs)
                try:
                    tw = draw.textlength(content, font=font)
                except Exception:  # noqa: BLE001
                    tw = len(content) * fs * 0.6
                if anchor == "middle":
                    px -= tw / 2
                elif anchor == "end":
                    px -= tw
                draw.text((px, py - fs * 0.8), content, font=font, fill=fill_color)
            else:
                warnings.append(f"不支持的元素 <{tag}>，已跳过")
            walk(child)

    walk(root)
    return img, warnings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="svg_fallback.py", description="纯 Python SVG 子集渲染（兜底）")
    parser.add_argument("--svg", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--height", type=int, required=True)
    args = parser.parse_args(argv)

    try:
        text = Path(args.svg).read_text(encoding="utf-8")
        img, warnings = render_svg(text, args.width, args.height)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, format="PNG")
    print(json.dumps({"status": "success", "engine": "fallback", "out": str(out),
                      "warnings": warnings}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())