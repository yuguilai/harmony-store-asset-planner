#!/usr/bin/env python3
"""browser_util.py — 启动可用的 chromium（自动探测已安装的浏览器可执行文件）。

覆盖三类来源：
  1. playwright 浏览器目录（Linux / Windows / macOS，含 headless shell）
  2. 系统 Chrome / Edge（Windows / macOS / Linux）
  3. 环境变量 PLAYWRIGHT_BROWSERS_PATH 指定的目录
"""

from __future__ import annotations

import glob
import os
from pathlib import Path

SYSTEM_BROWSERS = [
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/snap/bin/chromium",
]


def _playwright_roots() -> list[str]:
    roots = []
    env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if env:
        roots.append(env)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(str(Path(local) / "ms-playwright"))
    roots += [
        str(Path.home() / ".cache" / "ms-playwright"),
        str(Path.home() / "Library" / "Caches" / "ms-playwright"),
        "/root/.cache/ms-playwright",
    ]
    return roots


def _playwright_patterns() -> list[str]:
    return [
        "chromium-*/chrome-linux/chrome",
        "chromium-*/chrome-linux/headless_shell",
        "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-headless-shell-linux-arm64/chrome-headless-shell",
        "chromium-*/chrome-win/chrome.exe",
        "chromium-*/chrome-win64/chrome.exe",
        "chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe",
        "chromium_headless_shell-*/chrome-headless-shell-win32/chrome-headless-shell.exe",
        "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-mac-arm64/Chromium.app/Contents/MacOS/Chromium",
    ]


def find_chromium_executable() -> str | None:
    seen = set()
    for root in _playwright_roots():
        if not root or not Path(root).is_dir():
            continue
        for pattern in _playwright_patterns():
            for found in sorted(glob.glob(str(Path(root) / pattern)), reverse=True):
                if found in seen:
                    continue
                seen.add(found)
                if Path(found).exists():
                    return found
    for candidate in SYSTEM_BROWSERS:
        if Path(candidate).exists():
            return candidate
    return None


def launch_chromium(p, headless: bool = True):
    """优先用默认配置启动；失败时回退到探测到的可执行文件。"""
    errors = []
    try:
        return p.chromium.launch(headless=headless)
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))

    exe = find_chromium_executable()
    if exe:
        try:
            return p.chromium.launch(headless=headless, executable_path=exe)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

    hint = "请运行 `python -m playwright install chromium`，或安装系统 Chrome/Edge。"
    detail = (" 最近错误：" + errors[-1]) if errors else ""
    raise RuntimeError("无法启动 chromium。" + hint + detail)


if __name__ == "__main__":
    found = find_chromium_executable()
    print(found or "未找到可用的 chromium 可执行文件")