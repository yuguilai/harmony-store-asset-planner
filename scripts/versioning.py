#!/usr/bin/env python3
"""versioning.py — 产物编号命名与版本管理。

规则：每件产物按「页面名-版本号」命名（如 主页-1、主页-2）。
迭代时生成新版本号，**旧版本一律保留**，不覆盖，供对比；可指定某一版为最终版。

用法:
    python versioning.py --workspace out --name 主页 --action allocate --exts svg,png
    python versioning.py --workspace out --name 主页 --action register --version 2 --files out/主页/主页-2.svg,out/主页/主页-2.png
    python versioning.py --workspace out --name 主页 --action list
    python versioning.py --workspace out --name 主页 --action set-final --version 2

输出 stdout JSON。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


_ILLEGAL_CHARS = set('/\\:*?"<>|')
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def sanitize_name(name: str) -> str:
    """产物名白名单净化：拒绝路径分隔符、穿越、Windows 保留名等。"""
    name = (name or "").strip()
    if not name:
        raise ValueError("产物名不能为空")
    if any(ch in _ILLEGAL_CHARS or ord(ch) < 32 for ch in name):
        raise ValueError('产物名含非法字符（不允许 / \\ : * ? " < > | 或控制字符）')
    if ".." in name:
        raise ValueError("产物名不允许包含 '..'（防止路径穿越）")
    if name.split(".")[0].upper() in _WIN_RESERVED:
        raise ValueError(f"产物名 {name!r} 是 Windows 保留名，请换一个")
    if name.endswith((".", " ")):
        raise ValueError("产物名不能以点或空格结尾")
    if len(name) > 100:
        name = name[:100]
    return name


def _name_dir(workspace: str, name: str) -> Path:
    root = Path(workspace).resolve()
    target = (root / sanitize_name(name)).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"产物名越出 workspace: {name!r}") from exc
    return target


def load_index(workspace: str, name: str) -> dict:
    path = _name_dir(workspace, name) / "index.json"
    if path.exists():
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return {"name": name, "versions": [], "files": {}, "final": None}


def save_index(workspace: str, name: str, index: dict) -> None:
    path = _name_dir(workspace, name) / "index.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=2)


def next_version(workspace: str, name: str) -> int:
    idx = load_index(workspace, name)
    return (max(idx["versions"]) if idx["versions"] else 0) + 1


def allocate(workspace: str, name: str, exts: list[str]) -> dict:
    """分配新版本号并返回各格式的目标路径（不创建文件）。"""
    name = sanitize_name(name)
    version = next_version(workspace, name)
    targets = {
        ext: str(_name_dir(workspace, name) / f"{name}-{version}.{ext}")
        for ext in exts
    }
    return {"name": name, "version": version, "targets": targets}


def register(workspace: str, name: str, version: int, files: list[str]) -> dict:
    """登记某版本产物文件；已存在的版本号不会丢失文件。"""
    name = sanitize_name(name)
    idx = load_index(workspace, name)
    if version not in idx["versions"]:
        idx["versions"] = sorted(set(idx["versions"] + [version]))
    existing = idx.setdefault("files", {}).setdefault(str(version), [])
    for f in files:
        if f not in existing:
            existing.append(f)
    save_index(workspace, name, idx)
    return idx


def set_final(workspace: str, name: str, version: int) -> dict:
    name = sanitize_name(name)
    idx = load_index(workspace, name)
    if version not in idx["versions"]:
        raise ValueError(f"版本 {version} 不存在，可选: {idx['versions']}")
    idx["final"] = version
    save_index(workspace, name, idx)
    return idx


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="versioning.py", description="产物编号命名与版本管理")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--name", required=True, help="产物名，如 主页")
    parser.add_argument("--action", required=True,
                        choices=["allocate", "register", "list", "set-final"])
    parser.add_argument("--exts", default="", help="allocate 用，逗号分隔，如 svg,png")
    parser.add_argument("--version", type=int, default=None)
    parser.add_argument("--files", default="", help="register 用，逗号分隔")
    args = parser.parse_args(argv)

    try:
        if args.action == "allocate":
            exts = [e.strip() for e in args.exts.split(",") if e.strip()]
            result = allocate(args.workspace, args.name, exts)
        elif args.action == "register":
            if args.version is None:
                print("ERROR: register 需要 --version", file=sys.stderr)
                return 2
            files = [f.strip() for f in args.files.split(",") if f.strip()]
            result = register(args.workspace, args.name, args.version, files)
        elif args.action == "set-final":
            if args.version is None:
                print("ERROR: set-final 需要 --version", file=sys.stderr)
                return 2
            result = set_final(args.workspace, args.name, args.version)
        else:
            result = load_index(args.workspace, args.name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())