#!/usr/bin/env python3
"""spec.py — AppGallery 上架素材规格事实源（single source of truth）。

所有校验、生成、矩阵扫描共用此脚本暴露的规格数据，避免多处硬编码。

用法:
    python spec.py devices
    python spec.py asset --device phone --id icon
    python spec.py limits --kind short_description --locale zh
    python spec.py limits --kind release_notes --site chinese_mainland
    python spec.py matrix --devices phone,tablet,pc --locales zh,en

约定:
    - 规格数据位于 <skill>/assets/spec/specs.json，基于脚本自身位置解析，不依赖 cwd。
    - 结构化结果写 stdout（JSON），进度与错误写 stderr。
    - 失败返回非零退出码。

作为库使用:
    import spec
    spec.get_device("phone")            # -> dict
    list(spec.iter_assets("phone"))     # -> 每个素材的规格 dict
    spec.get_text_limit("short_description", locale="zh")
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SPEC_FILE = Path(__file__).resolve().parent.parent / "assets" / "spec" / "specs.json"

_cache: dict | None = None


class SpecError(Exception):
    """规格相关的可预期错误。"""


def load_specs() -> dict:
    """加载规格文件（带缓存）。"""
    global _cache
    if _cache is None:
        if not SPEC_FILE.exists():
            raise SpecError(f"规格文件不存在: {SPEC_FILE}")
        try:
            with open(SPEC_FILE, "r", encoding="utf-8") as fh:
                _cache = json.load(fh)
        except json.JSONDecodeError as exc:
            raise SpecError(f"规格文件 JSON 解析失败: {exc}") from exc
    return _cache


def list_devices() -> list[str]:
    return list(load_specs()["devices"].keys())


def get_device(device: str) -> dict:
    devices = load_specs()["devices"]
    if device not in devices:
        raise SpecError(f"未知设备 '{device}'，可选: {', '.join(list_devices())}")
    return devices[device]


def iter_assets(device: str):
    """按顺序产出该设备的所有素材规格（icon / screenshot* / video），附带 group 字段。"""
    dev = get_device(device)
    if dev.get("icon"):
        yield dict(dev["icon"], group="icon")
    for shot in dev.get("screenshots", []):
        yield dict(shot, group="screenshot")
    if dev.get("video"):
        yield dict(dev["video"], group="video")


def find_asset(device: str, asset_id: str) -> dict:
    for asset in iter_assets(device):
        if asset["id"] == asset_id:
            return asset
    raise SpecError(f"设备 '{device}' 无素材 '{asset_id}'")


def get_text_limit(kind: str, locale: str | None = None, site: str | None = None) -> int:
    """返回指定文案类型的字符上限。"""
    limits = load_specs()["text_limits"]
    if kind not in limits:
        raise SpecError(f"未知文案类型 '{kind}'，可选: {', '.join(limits.keys())}")
    entry = limits[kind]
    if kind == "short_description":
        if locale not in ("zh", "en"):
            raise SpecError(f"short_description 需要 locale 为 zh 或 en，收到: {locale}")
        return entry[locale]["max_chars"]
    if kind == "app_description":
        return entry["max_chars"]
    if kind == "release_notes":
        if site not in ("chinese_mainland", "non_chinese_mainland"):
            raise SpecError(f"release_notes 需要 site 为 chinese_mainland 或 non_chinese_mainland，收到: {site}")
        return entry[site]["max_chars"]
    raise SpecError(f"无上限定义的文案类型: {kind}")


def get_poster_presets() -> list[dict]:
    return load_specs()["poster_presets"]["sizes"]


def build_matrix(devices: list[str], locales: list[str], groups=("icon", "screenshot", "video")) -> list[dict]:
    """生成 设备 × 素材 × 语言 的矩阵骨架（尚不含状态）。"""
    cells = []
    for dev in devices:
        for asset in iter_assets(dev):
            if asset["group"] not in groups:
                continue
            for loc in locales:
                cells.append({
                    "device": dev,
                    "asset_id": asset["id"],
                    "asset_group": asset["group"],
                    "locale": loc,
                    "required": asset.get("required", False),
                    "count": asset.get("count", {}),
                })
    return cells


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _emit(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _cmd_devices(_args) -> int:
    specs = load_specs()
    _emit({
        "devices": [{"id": d, "label": specs["devices"][d].get("label", d)} for d in list_devices()],
    })
    return 0


def _cmd_asset(args) -> int:
    _emit(find_asset(args.device, args.id))
    return 0


def _cmd_list_assets(args) -> int:
    _emit({"device": args.device, "assets": [
        {"id": a["id"], "group": a["group"], "required": a.get("required", False), "count": a.get("count", {})}
        for a in iter_assets(args.device)
    ]})
    return 0


def _cmd_limits(args) -> int:
    limit = get_text_limit(args.kind, locale=args.locale, site=args.site)
    _emit({"kind": args.kind, "locale": args.locale, "site": args.site, "max_chars": limit})
    return 0


def _cmd_matrix(args) -> int:
    devices = [d.strip() for d in args.devices.split(",") if d.strip()]
    locales = [l.strip() for l in args.locales.split(",") if l.strip()]
    for d in devices:
        get_device(d)  # 触发校验
    _emit({"devices": devices, "locales": locales, "cells": build_matrix(devices, locales)})
    return 0


def _cmd_poster(args) -> int:
    _emit({"poster_presets": get_poster_presets()})
    return 0


def _cmd_version(_args) -> int:
    specs = load_specs()
    _emit({
        "schema_version": specs.get("schema_version"),
        "checked_at": specs.get("checked_at"),
        "source_refs": specs.get("source_refs", {}),
        "devices": list_devices(),
    })
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="spec.py", description="素材规格事实源查询")
    sub = parser.add_subparsers(dest="command", required=True)

    p_dev = sub.add_parser("devices", help="列出所有设备")
    p_dev.set_defaults(func=_cmd_devices)

    p_asset = sub.add_parser("asset", help="查询单个素材规格")
    p_asset.add_argument("--device", required=True)
    p_asset.add_argument("--id", required=True)
    p_asset.set_defaults(func=_cmd_asset)

    p_list = sub.add_parser("list-assets", help="列出某设备全部素材")
    p_list.add_argument("--device", required=True)
    p_list.set_defaults(func=_cmd_list_assets)

    p_limits = sub.add_parser("limits", help="查询文案字符上限")
    p_limits.add_argument("--kind", required=True)
    p_limits.add_argument("--locale", default=None)
    p_limits.add_argument("--site", default=None)
    p_limits.set_defaults(func=_cmd_limits)

    p_matrix = sub.add_parser("matrix", help="生成矩阵骨架")
    p_matrix.add_argument("--devices", required=True, help="逗号分隔，如 phone,tablet,pc")
    p_matrix.add_argument("--locales", required=True, help="逗号分隔，如 zh,en")
    p_matrix.set_defaults(func=_cmd_matrix)

    p_poster = sub.add_parser("poster-presets", help="列海报预设尺寸")
    p_poster.set_defaults(func=_cmd_poster)

    p_ver = sub.add_parser("version", help="输出规格版本与来源")
    p_ver.set_defaults(func=_cmd_version)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SpecError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())