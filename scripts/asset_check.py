#!/usr/bin/env python3
"""asset_check.py — 单件素材规格校验（确定性）。

同时作为库被 scan_assets.py 复用；作为 CLI 可对单件或一批文件自检。

能力:
    - 图片：格式、尺寸、体积、正方形、透明背景、动图（依赖 Pillow）
    - 视频：容器、分辨率、时长（内置轻量 ISO-BMFF 解析，不依赖 ffmpeg）

用法:
    python asset_check.py --file icon.png --device watch --asset-id icon
    python asset_check.py --manifest items.json

manifest 格式:
    {"items": [{"path": "...", "device": "phone", "asset_id": "landscape"}, ...]}

输出 stdout JSON；错误 stderr；有不合格项退出码 2，仅告警退出码 1。
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec  # noqa: E402

VIDEO_EXT = {".mov", ".mp4", ".m4v"}

FORMAT_ALIASES = {"jpeg": "jpg", "jpg": "jpg", "png": "png", "gif": "gif", "webp": "webp"}


# ---------------------------------------------------------------------------
# 图片元数据
# ---------------------------------------------------------------------------

def read_image_meta(path: str) -> dict:
    """读取图片元数据。依赖 Pillow。"""
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("缺少 Pillow，无法校验图片") from exc

    meta: dict = {"width": None, "height": None, "format": None,
                  "size_bytes": None, "animated": False, "has_transparency": False,
                  "background_transparent": False, "text_meta": ""}
    meta["size_bytes"] = Path(path).stat().st_size
    with Image.open(path) as im:
        meta["width"], meta["height"] = im.size
        meta["format"] = (im.format or "").lower()
        texts = []
        for key in ("Description", "Title", "Author", "Software", "Comment"):
            if im.info.get(key):
                texts.append(str(im.info[key]))
        text_dict = getattr(im, "text", None)
        if isinstance(text_dict, dict):
            texts.extend(str(v) for v in text_dict.values())
        meta["text_meta"] = " ".join(texts)[:500]
        n_frames = getattr(im, "n_frames", 1)
        meta["animated"] = bool(getattr(im, "is_animated", False)) or n_frames > 1
        has_alpha = im.mode in ("RGBA", "LA") or "transparency" in im.info
        if has_alpha:
            rgba = im.convert("RGBA")
            alpha = rgba.getchannel("A")
            meta["has_transparency"] = alpha.getextrema()[0] < 255
            w, h = rgba.size
            px = rgba.load()
            m = min(32, max(1, int(min(w, h) * 0.05)))
            transparent_corners = True
            for cx, cy in [(0, 0), (w - m, 0), (0, h - m), (w - m, h - m)]:
                for x in range(cx, cx + m):
                    for y in range(cy, cy + m):
                        if px[x, y][3] >= 255:
                            transparent_corners = False
                            break
                    if not transparent_corners:
                        break
                if not transparent_corners:
                    break
            meta["background_transparent"] = transparent_corners
    return meta


# ---------------------------------------------------------------------------
# 视频元数据（轻量 ISO-BMFF 解析，替代 ffmpeg）
# ---------------------------------------------------------------------------

def _iter_boxes(fh, start: int, end: int):
    pos = start
    while pos + 8 <= end:
        fh.seek(pos)
        hdr = fh.read(8)
        if len(hdr) < 8:
            break
        size = struct.unpack(">I", hdr[:4])[0]
        typ = hdr[4:8].decode("latin-1", "replace")
        head = 8
        if size == 1:
            ext = fh.read(8)
            if len(ext) < 8:
                break
            size = struct.unpack(">Q", ext)[0]
            head = 16
        elif size == 0:
            size = end - pos
        if size < head:
            break
        yield typ, pos + head, pos + size
        pos += size


def _parse_trak(fh, s: int, e: int, meta: dict) -> None:
    for typ, bs, be in _iter_boxes(fh, s, e):
        if typ == "tkhd":
            fh.seek(bs)
            data = fh.read(be - bs)
            if len(data) >= 8:
                w = struct.unpack(">I", data[-8:-4])[0] >> 16
                h = struct.unpack(">I", data[-4:])[0] >> 16
                if meta["width"] is None and w and h:
                    meta["width"], meta["height"] = w, h


def _parse_moov(fh, s: int, e: int, meta: dict) -> None:
    for typ, bs, be in _iter_boxes(fh, s, e):
        if typ == "mvhd":
            fh.seek(bs)
            data = fh.read(be - bs)
            if not data:
                continue
            version = data[0]
            if version == 1 and len(data) >= 32:
                timescale = struct.unpack(">I", data[20:24])[0]
                duration = struct.unpack(">Q", data[24:32])[0]
            elif len(data) >= 20:
                timescale = struct.unpack(">I", data[12:16])[0]
                duration = struct.unpack(">I", data[16:20])[0]
            else:
                continue
            if timescale:
                meta["duration_sec"] = round(duration / timescale, 3)
        elif typ == "trak":
            _parse_trak(fh, bs, be, meta)


def read_video_meta(path: str) -> dict:
    """读取 MOV/MP4 容器分辨率与时长（不依赖 ffmpeg）。"""
    meta: dict = {"container": None, "brand": None, "duration_sec": None,
                  "width": None, "height": None, "size_bytes": Path(path).stat().st_size}
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        total = fh.tell()
        for typ, bs, be in _iter_boxes(fh, 0, total):
            if typ == "ftyp":
                fh.seek(bs)
                meta["brand"] = fh.read(4).decode("latin-1", "replace")
            elif typ == "moov":
                _parse_moov(fh, bs, be, meta)
    meta["container"] = "mov" if (meta["brand"] or "").startswith("qt") else "mp4"
    return meta


# ---------------------------------------------------------------------------
# 校验逻辑
# ---------------------------------------------------------------------------

def _ratio(w: int, h: int) -> str:
    from math import gcd
    if not w or not h:
        return "?"
    g = gcd(w, h)
    return f"{w // g}:{h // g}"


def _size_mb(n: int | None) -> float | None:
    return round(n / (1024 * 1024), 3) if n is not None else None


def _content_stats(path: str) -> tuple[float, int, bool]:
    """估算画面有效内容占比、64×64 降采样颜色数、是否含透明背景。

    透明图按 alpha>16 的像素占比；不透明图按「非主色像素占比」（主色视为背景）。
    """
    from PIL import Image
    with Image.open(path) as im:
        rgba = im.convert("RGBA")
        small = rgba.resize((64, 64))
    px = small.load()
    total = 64 * 64
    has_alpha = small.getchannel("A").getextrema()[0] < 255
    if has_alpha:
        opaque = sum(1 for x in range(64) for y in range(64) if px[x, y][3] > 16)
        colors = small.getcolors(maxcolors=total)
        return opaque / total, (len(colors) if colors else total), True
    rgb = small.convert("RGB")
    colors = rgb.getcolors(maxcolors=total)
    if colors is None:
        return 1.0, total, False
    colors.sort(reverse=True)
    return (total - colors[0][0]) / total, len(colors), False


def _aspect_ok(w: int, h: int, ratio: str, tol: float) -> bool:
    """按比例 + 相对容差判断尺寸是否符合（替代精确像素匹配）。"""
    try:
        aw, ah = (float(x) for x in ratio.split(":"))
    except (ValueError, AttributeError):
        return False
    if not w or not h or ah == 0:
        return False
    target = aw / ah
    return abs((w / h) - target) <= tol * target


def check_image(path: str, asset: dict) -> dict:
    issues, warnings = [], []
    meta = read_image_meta(path)
    w, h = meta["width"], meta["height"]
    fmt = FORMAT_ALIASES.get(meta["format"], meta["format"])

    allowed_formats = [f.lower() for f in asset.get("formats", [])]
    if allowed_formats and fmt not in allowed_formats:
        issues.append(f"格式 {meta['format']} 不在允许列表 {allowed_formats}")

    dims = [tuple(d) for d in asset.get("dimensions", [])]
    aspect = asset.get("aspect_ratio")
    if isinstance(aspect, str):
        tol = float(asset.get("aspect_tolerance", 0.02))
        min_size = asset.get("min_size")
        if not _aspect_ok(w, h, aspect, tol):
            hint = f"，推荐 {dims[0][0]}×{dims[0][1]}" if dims else ""
            issues.append(
                f"比例 {_ratio(w, h)}（{w}×{h}）不符合 {aspect}（容差 {tol * 100:.0f}%）"
                f"；请裁切或加边到 {aspect}{hint}")
        elif min_size and (w < min_size[0] or h < min_size[1]):
            issues.append(f"分辨率 {w}×{h} 低于最低要求 {min_size[0]}×{min_size[1]}")
        elif dims and (w, h) not in dims:
            warnings.append(
                f"比例正确但非推荐尺寸 {w}×{h}；建议 {dims[0][0]}×{dims[0][1]}（不影响合规）")
    elif dims:
        if (w, h) not in dims:
            ratio_ok = any(_ratio(w, h) == _ratio(*d) for d in dims)
            if ratio_ok:
                warnings.append(f"尺寸 {w}×{h} 比例正确但非精确规格，建议按 {dims[0][0]}×{dims[0][1]} 重制")
            else:
                want = " 或 ".join(f"{d[0]}×{d[1]}" for d in dims)
                issues.append(f"尺寸 {w}×{h} 不符合规格（应为 {want}）")

    if asset.get("shape") == "square" and w != h:
        issues.append(f"要求正方形，实际 {w}×{h}")

    max_mb = asset.get("max_size_mb")
    if max_mb is not None and meta["size_bytes"] > max_mb * 1024 * 1024:
        issues.append(f"文件 {_size_mb(meta['size_bytes'])}MB 超过上限 {max_mb}MB")

    if asset.get("transparent_required"):
        if fmt != "png":
            issues.append("要求透明背景，必须是 PNG")
        elif not meta.get("background_transparent"):
            issues.append("要求透明背景，但图标边缘/四角存在不透明区域（背景未抠净）")

    if not asset.get("animated_allowed", True) and meta["animated"]:
        issues.append("不允许动图")

    # 疑似空白/渲染失败检测：透明图与不透明图采用不同占比口径
    content_ratio, unique_colors, has_alpha = _content_stats(path)
    meta["content_ratio"] = round(content_ratio, 4)
    meta["unique_colors_64"] = unique_colors
    # 真正的空白 = 几乎单一颜色且内容极少；极简设计（>=3 色）不硬失败
    if content_ratio < 0.02 and unique_colors <= 3:
        issues.append(
            f"疑似空白图：有效内容仅 {content_ratio * 100:.1f}% 且颜色仅 {unique_colors} 种，"
            "可能是渲染失败或素材本身为空")
    elif content_ratio < 0.15 and unique_colors <= 3:
        warnings.append(
            f"画面较简洁（内容 {content_ratio * 100:.1f}% / 颜色 {unique_colors} 种）；"
            "若为极简设计可忽略，若为渲染失败请重做")
    elif unique_colors < 8:
        warnings.append(f"降采样后颜色数较少（{unique_colors} 种），请人工确认画面是否完整")

    # debug / 测试文案检测（元数据 + 文件名，仅告警）
    debug_pat = re.compile(r"debug|test|draft|测试|调试|水印", re.I)
    if debug_pat.search(Path(path).name):
        warnings.append(f"文件名含调试/测试字样（{Path(path).name}），上传前建议改名")
    if debug_pat.search(str(meta.get("text_meta", ""))):
        warnings.append("图片元数据含调试/测试字样，上传前建议清理")

    return {"path": str(path), "type": "image", "meta": meta,
            "ok": not issues, "issues": issues, "warnings": warnings}


def check_video(path: str, asset: dict) -> dict:
    issues, warnings = [], []
    meta = read_video_meta(path)
    ext = Path(path).suffix.lower().lstrip(".")
    allowed_formats = [f.lower() for f in asset.get("formats", [])]
    if allowed_formats and ext not in allowed_formats and meta["container"] not in allowed_formats:
        issues.append(f"容器/扩展名 {ext} 不在允许列表 {allowed_formats}")

    dims = [tuple(d) for d in asset.get("dimensions", [])]
    w, h = meta["width"], meta["height"]
    if meta["duration_sec"] is None and not (w and h):
        issues.append("视频文件损坏或缺少 moov：无法解析时长与分辨率")
    if dims and w and h:
        if (w, h) not in dims:
            issues.append(f"分辨率 {w}×{h} 不符合规格（应为 " +
                          " 或 ".join(f"{d[0]}×{d[1]}" for d in dims) + "）")
    elif dims and not (w and h):
        issues.append("无法解析视频分辨率（文件可能损坏或缺少 moov）")

    dur = asset.get("duration_sec")
    if dur and meta["duration_sec"] is not None:
        d = meta["duration_sec"]
        if d < dur["min"] or d > dur["max"]:
            issues.append(f"时长 {d}s 超出 {dur['min']}~{dur['max']}s")
    elif dur and meta["duration_sec"] is None:
        issues.append("无法解析视频时长（文件可能损坏或缺少 moov）")

    max_mb = asset.get("max_size_mb")
    if max_mb is not None and meta["size_bytes"] > max_mb * 1024 * 1024:
        issues.append(f"文件 {_size_mb(meta['size_bytes'])}MB 超过上限 {max_mb}MB")

    return {"path": str(path), "type": "video", "meta": meta,
            "ok": not issues, "issues": issues, "warnings": warnings}


def check_item(device: str, asset_id: str, path: str) -> dict:
    """按设备+素材类型校验单个文件。"""
    asset = spec.find_asset(device, asset_id)
    ext = Path(path).suffix.lower()
    if ext in VIDEO_EXT or asset.get("group") == "video":
        result = check_video(path, asset)
    else:
        result = check_image(path, asset)
    result["device"] = device
    result["asset_id"] = asset_id
    result["asset_group"] = asset.get("group")
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="asset_check.py", description="单件素材规格校验")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", help="待校验文件路径")
    src.add_argument("--manifest", help="批量清单 JSON")
    parser.add_argument("--device")
    parser.add_argument("--asset-id")
    args = parser.parse_args(argv)

    results = []
    try:
        if args.file is not None:
            if not (args.device and args.asset_id):
                print("ERROR: --file 需要同时指定 --device 与 --asset-id", file=sys.stderr)
                return 2
            if not Path(args.file).exists():
                print(f"ERROR: 文件不存在: {args.file}", file=sys.stderr)
                return 2
            results.append(check_item(args.device, args.asset_id, args.file))
        else:
            mpath = Path(args.manifest)
            if not mpath.exists():
                print(f"ERROR: 清单不存在: {mpath}", file=sys.stderr)
                return 2
            with open(mpath, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            for item in data.get("items", []):
                f = item.get("path", "")
                if not Path(f).exists():
                    results.append({"path": f, "ok": False, "issues": ["文件不存在"], "warnings": []})
                    continue
                results.append(check_item(item["device"], item["asset_id"], f))
    except spec.SpecError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 校验失败: {exc}", file=sys.stderr)
        return 2

    any_fail = any(not r["ok"] for r in results)
    any_warn = any(r.get("warnings") for r in results)
    print(json.dumps({"status": "fail" if any_fail else ("warn" if any_warn else "pass"),
                      "results": results}, ensure_ascii=False, indent=2))
    return 2 if any_fail else (1 if any_warn else 0)


if __name__ == "__main__":
    sys.exit(main())