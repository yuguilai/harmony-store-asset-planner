#!/usr/bin/env python3
"""render_video.py — 宣传视频渲染调度（独立可选模块）。

技术路线：确定性逐帧渲染（代码即画面）+ WebCodecs 编码 + 自研 muxer。
    - 帧画面由 frame-engine.js 的确定性函数生成，任意时间点结果唯一可复现。
    - 编码：chromium 内 WebCodecs VP9。
    - 封装：muxers.js 输出 WebM，并可选输出 VP9-in-MP4。

输出语义（避免误导）：
    - 有 ffmpeg：主输出 **H.264 MP4**（AGC 可直接上传）+ WebM。
    - 无 ffmpeg：主输出 **WebM**（不把 VP9 命名为 .mp4）；如确需 VP9-in-MP4，
      使用 --vp9-mp4 显式生成 `-vp9.mp4`，并在结果中注明不可直传 AGC。

用法:
    python render_video.py --name 宣传片 --workspace out --duration 15 \
        --style ui-flash --title "随手记账" --subtitle "每一笔都清清楚楚"
    python render_video.py --name 宣传片 --workspace out --images a.png --frames-out

输出 stdout JSON。
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import versioning  # noqa: E402

RUNNER = Path(__file__).resolve().parent.parent / "assets" / "video-engine" / "video-runner.html"
ORIENTATIONS = {"landscape": (1280, 720), "portrait": (720, 1280)}


def _data_url(path: str) -> str:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"图片不存在: {path}")
    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    with open(p, "rb") as fh:
        return f"data:{mime};base64,{base64.b64encode(fh.read()).decode('ascii')}"


def _ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def _transcode_h264(webm_path: Path, mp4_path: Path, fps: int) -> bool:
    ffmpeg = _ffmpeg_path()
    if not ffmpeg:
        return False
    cmd = [ffmpeg, "-y", "-i", str(webm_path), "-c:v", "libx264",
           "-pix_fmt", "yuv420p", "-r", str(fps), "-movflags", "+faststart", str(mp4_path)]
    try:
        subprocess.run(cmd, check=True, capture_output=True)
        return mp4_path.exists() and mp4_path.stat().st_size > 0
    except (subprocess.CalledProcessError, OSError):
        return False


def render(name, workspace, orientation="landscape", duration=15, fps=24,
           style="ui-flash", title=None, subtitle=None, features=None,
           images=None, bitrate=3000000, export_frames=False,
           allow_vp9_mp4=False) -> dict:
    if not RUNNER.exists():
        raise FileNotFoundError(f"渲染页不存在: {RUNNER}")
    if orientation not in ORIENTATIONS:
        raise ValueError(f"未知方向 '{orientation}'，可选: {', '.join(ORIENTATIONS)}")
    if not (15 <= duration <= 30):
        raise ValueError("时长须在 15~30 秒（主动收窄以控制内存与渲染时间）")
    width, height = ORIENTATIONS[orientation]

    image_urls = [_data_url(p) for p in (images or [])]
    total_frames = max(1, round(duration * fps))
    frame_indices = ([0, total_frames // 4, total_frames // 2,
                      (3 * total_frames) // 4, total_frames - 1] if export_frames else [])

    opts = {
        "width": width, "height": height, "fps": fps, "durationMs": duration * 1000,
        "style": style, "title": title, "subtitle": subtitle,
        "features": features or ["快速记账", "自动报表", "多端同步"],
        "imageDataUrls": image_urls, "bitrate": bitrate,
        "frameIndices": frame_indices,
    }

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("缺少 playwright，无法渲染视频") from exc

    with sync_playwright() as p:
        import browser_util
        browser = browser_util.launch_chromium(p)
        page = browser.new_page()
        page.goto(RUNNER.as_uri())
        result = page.evaluate("(opts) => window.__renderVideo(opts)", opts)
        browser.close()

    alloc = versioning.allocate(workspace, name, ["webm", "mp4", "vp9mp4"])
    version = alloc["version"]
    webm_path = Path(alloc["targets"]["webm"])
    mp4_path = Path(alloc["targets"]["mp4"])
    vp9_path = Path(alloc["targets"]["vp9mp4"]).with_suffix("")
    vp9_path = Path(str(vp9_path) + "-vp9.mp4")
    webm_path.parent.mkdir(parents=True, exist_ok=True)

    webm_path.write_bytes(base64.b64decode(result["webm"]))
    produced = [str(webm_path)]

    mp4_out = None
    vp9_out = None
    codec = "VP9 (WebCodecs)"
    note = ""

    if _ffmpeg_path() and _transcode_h264(webm_path, mp4_path, fps):
        mp4_out = str(mp4_path)
        produced.append(mp4_out)
        codec = "H.264 (ffmpeg)"
        note = "已用 ffmpeg 转码为 H.264 MP4，可直接上传 AGC。"
    else:
        if allow_vp9_mp4:
            vp9_path.write_bytes(base64.b64decode(result["mp4"]))
            vp9_out = str(vp9_path)
            produced.append(vp9_out)
            note = ("未找到 ffmpeg：主输出为 WebM；另按要求生成 VP9-in-MP4（-vp9.mp4），"
                    "该文件不可直接上传 AGC，需转 H.264。")
        else:
            note = ("未找到 ffmpeg：已输出 WebM。AGC 上架要求 H.264 MP4，"
                    "请安装 ffmpeg 后重跑，或用 --vp9-mp4 显式生成仅用于演示的 VP9 MP4。")

    frame_dir = None
    if export_frames and result.get("samples"):
        frame_dir = webm_path.parent / f"{name}-{version}-frames"
        frame_dir.mkdir(parents=True, exist_ok=True)
        for s in result["samples"]:
            raw = s["dataUrl"].split(",", 1)[1]
            fp = frame_dir / f"frame-{s['index']:05d}.png"
            fp.write_bytes(base64.b64decode(raw))
            produced.append(str(fp))

    versioning.register(workspace, name, version, produced)

    return {
        "name": name, "version": version, "orientation": orientation,
        "resolution": f"{width}x{height}", "fps": fps, "duration_sec": duration,
        "style": style, "frames": result["frames"], "codec": codec,
        "outputs": {"webm": str(webm_path), "mp4": mp4_out,
                    "vp9_mp4": vp9_out,
                    "frames_dir": str(frame_dir) if frame_dir else None},
        "bytes": result["size"],
        "note": note,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="render_video.py", description="宣传视频渲染（独立可选）")
    parser.add_argument("--name", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--orientation", default="landscape", choices=["landscape", "portrait"])
    parser.add_argument("--duration", type=int, default=15)
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--style", default="ui-flash", choices=["ui-flash", "feature-narrative"])
    parser.add_argument("--title", default=None)
    parser.add_argument("--subtitle", default=None)
    parser.add_argument("--features", default="", help="逗号分隔，叙事风格功能点")
    parser.add_argument("--images", default="", help="逗号分隔的截图，用作快闪画面")
    parser.add_argument("--bitrate", type=int, default=3000000)
    parser.add_argument("--frames-out", action="store_true", dest="frames_out")
    parser.add_argument("--vp9-mp4", action="store_true", dest="vp9_mp4",
                        help="无 ffmpeg 时额外生成 VP9-in-MP4（仅演示，不可直传）")
    args = parser.parse_args(argv)

    try:
        result = render(
            args.name, args.workspace, orientation=args.orientation,
            duration=args.duration, fps=args.fps, style=args.style,
            title=args.title, subtitle=args.subtitle,
            features=[f.strip() for f in args.features.split(",") if f.strip()] or None,
            images=[f.strip() for f in args.images.split(",") if f.strip()],
            bitrate=args.bitrate, export_frames=args.frames_out,
            allow_vp9_mp4=args.vp9_mp4,
        )
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 视频渲染失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())