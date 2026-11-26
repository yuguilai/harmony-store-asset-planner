#!/usr/bin/env python3
"""scan_assets.py — 素材矩阵与缺口扫描。

按 设备 × 语言 × 素材类型 生成矩阵，逐格比对用户已有素材，输出：
    - 每格状态（缺失 / 数量不足 / 不合格 / 超量 / 合格 / 可选未提供 / 未选中方向）
    - 具体缺口描述（数量、比例、最小尺寸、格式、透明背景、方向一致性）
    - 手机/平板的横屏与竖屏属于同一 selection_group，**满足其一即通过**

用法:
    # 纯规划（无已有素材，全部标缺失）
    python scan_assets.py --devices phone,tablet,pc --locales zh,en

    # 带已有素材清单扫描
    python scan_assets.py --devices phone,tablet --locales zh --manifest items.json

    # 按约定目录扫描（<dir>/<device>/<asset_id>/<locale>/）
    python scan_assets.py --devices phone --locales zh --scan-dir ./my_assets

manifest 格式:
    {"items": [{"device": "phone", "asset_id": "landscape",
                "locale": "zh", "files": ["a.png", "b.png"]}]}

输出 stdout JSON；有缺口时退出码 2，仅告警退出码 1，全部齐备退出码 0。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec  # noqa: E402
import asset_check  # noqa: E402

LOCALE_LABEL = {"zh": "中文", "en": "英文"}


def _dim_hint(asset: dict) -> str:
    if asset.get("aspect_ratio"):
        parts = [f"比例 {asset['aspect_ratio']}"]
        if asset.get("min_size"):
            parts.append(f"不低于 {asset['min_size'][0]}×{asset['min_size'][1]}")
        dims = asset.get("dimensions", [])
        if dims:
            parts.append(f"推荐 {dims[0][0]}×{dims[0][1]}")
        return "，" + "，".join(parts)
    dims = asset.get("dimensions", [])
    if not dims:
        return ""
    return "，需要 " + " 或 ".join(f"{d[0]}×{d[1]}" for d in dims)


def _count_label(min_c: int, max_c: int) -> str:
    return f"{min_c} 张" if min_c == max_c else f"{min_c}~{max_c} 张"


def _collect_manifest(manifest_path: str | None) -> dict:
    """返回 {(device, asset_id, locale): [files...]}"""
    mapping: dict = {}
    if not manifest_path:
        return mapping
    path = Path(manifest_path)
    if not path.exists():
        raise FileNotFoundError(f"清单不存在: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError('清单格式错误：顶层应为 {"items": [ ... ]}')
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"清单格式错误：items[{idx}] 必须是对象")
        for field in ("device", "asset_id"):
            if field not in item:
                raise ValueError(
                    f"清单格式错误：items[{idx}] 缺少字段 '{field}'；"
                    '期望结构 {"device":"phone","asset_id":"landscape","locale":"zh","files":["a.png"]}')
        if not isinstance(item.get("files", []), list):
            raise ValueError(f"清单格式错误：items[{idx}].files 必须是数组")
        key = (item["device"], item["asset_id"], item.get("locale"))
        mapping.setdefault(key, []).extend(item.get("files", []))
    return mapping


def _collect_scan_dir(scan_dir: str | None, devices, locales) -> dict:
    """按约定目录结构收集文件：<dir>/<device>/<asset_id>/[<locale>/]*"""
    mapping: dict = {}
    if not scan_dir:
        return mapping
    root = Path(scan_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"扫描目录不存在: {root}")
    for device in devices:
        dev_dir = root / device
        if not dev_dir.is_dir():
            continue
        for asset_dir in sorted(p for p in dev_dir.iterdir() if p.is_dir()):
            asset_id = asset_dir.name
            for locale in locales:
                loc_dir = asset_dir / locale
                if loc_dir.is_dir():
                    files = sorted(str(f) for f in loc_dir.rglob("*") if f.is_file())
                    mapping.setdefault((device, asset_id, locale), []).extend(files)
                else:
                    files = sorted(str(f) for f in asset_dir.rglob("*") if f.is_file())
                    if files:
                        mapping.setdefault((device, asset_id, locale), []).extend(files)
    return mapping


def scan(devices, locales, manifest_path=None, scan_dir=None, selection_mode=None) -> dict:
    if selection_mode is None:
        selection_mode = spec.load_specs().get("rules", {}).get("screenshot_selection_mode", "both")
    selection_mode = str(selection_mode).lower()
    mapping = {}
    mapping.update(_collect_scan_dir(scan_dir, devices, locales))
    for key, files in _collect_manifest(manifest_path).items():
        mapping.setdefault(key, []).extend(files)

    cells = []
    direction_issues = []

    # 用户实际提交的截方向（用于视频方向一致性）
    device_screenshot_orients: dict = {}
    for (dev, aid, _loc), files in mapping.items():
        try:
            asset = spec.find_asset(dev, aid)
        except spec.SpecError:
            continue
        if asset.get("group") != "screenshot":
            continue
        for f in files:
            if not Path(f).exists():
                continue
            try:
                meta = asset_check.read_image_meta(f)
            except Exception:  # noqa: BLE001
                continue
            w, h = meta.get("width"), meta.get("height")
            if w and h:
                device_screenshot_orients.setdefault(dev, set()).add(
                    "landscape" if w >= h else "portrait")

    for device in devices:
        dev_label = spec.get_device(device).get("label", {}).get("zh", device)
        for asset in spec.iter_assets(device):
            asset_label = asset.get("label", {}).get("zh", asset["id"])
            count = asset.get("count", {})
            for locale in locales:
                files = mapping.get((device, asset["id"], locale), [])
                item_results = []
                invalid_issues = []
                video_orientations = []

                for f in files:
                    if not Path(f).exists():
                        item_results.append({"path": f, "ok": False, "issues": ["文件不存在"]})
                        invalid_issues.append(f"{Path(f).name}: 文件不存在")
                        continue
                    try:
                        res = asset_check.check_item(device, asset["id"], f)
                    except Exception as exc:  # noqa: BLE001
                        item_results.append({"path": f, "ok": False, "issues": [str(exc)]})
                        invalid_issues.append(f"{Path(f).name}: {exc}")
                        continue
                    item_results.append(res)
                    if not res["ok"]:
                        invalid_issues.extend(f"{Path(f).name}: {i}" for i in res["issues"])
                    if res["type"] == "video" and res["meta"].get("width") and res["meta"].get("height"):
                        video_orientations.append(
                            "landscape" if res["meta"]["width"] >= res["meta"]["height"] else "portrait")

                have = len(files)
                valid = sum(1 for r in item_results if r.get("ok"))
                required = asset.get("required", False)
                min_c, max_c = count.get("min", 0), count.get("max", 0)

                if have == 0:
                    status = "missing" if required else "optional_missing"
                elif invalid_issues:
                    status = "invalid"
                elif valid < min_c:
                    status = "insufficient"
                elif max_c and valid > max_c:
                    status = "over"
                else:
                    status = "ok"

                gap = ""
                if status == "missing":
                    gap = (f"{LOCALE_LABEL.get(locale, locale)} {dev_label} 端 {asset_label} 缺失"
                           f"（需 {_count_label(min_c, max_c)}{_dim_hint(asset)}）")
                elif status == "insufficient":
                    gap = (f"{LOCALE_LABEL.get(locale, locale)} {dev_label} 端 {asset_label} 只有 {valid} 张，"
                           f"至少需要 {min_c} 张{_dim_hint(asset)}")
                elif status == "invalid":
                    gap = (f"{LOCALE_LABEL.get(locale, locale)} {dev_label} 端 {asset_label} 存在不合格项：" +
                           "；".join(invalid_issues))
                elif status == "over":
                    gap = (f"{LOCALE_LABEL.get(locale, locale)} {dev_label} 端 {asset_label} "
                           f"超出上限 {max_c} 张（当前 {valid} 张）")

                cells.append({
                    "device": device, "asset_id": asset["id"], "asset_group": asset.get("group"),
                    "label": asset_label, "selection_group": asset.get("selection_group"),
                    "locale": locale, "required": required, "count": count,
                    "have": have, "valid": valid, "status": status,
                    "invalid_issues": invalid_issues, "items": item_results, "_gap": gap,
                })

                if asset.get("group") == "video" and video_orientations:
                    actual = device_screenshot_orients.get(device, set())
                    if actual:
                        for vo in set(video_orientations):
                            if vo not in actual:
                                direction_issues.append(
                                    f"{dev_label} 端视频方向（{vo}）与已提供截图方向（{sorted(actual)}）不一致")

    if selection_mode == "either":
        # ---- 横竖二选一：同一 selection_group 内满足其一即通过 ----
        groups: dict = {}
        for cell in cells:
            if cell.get("selection_group"):
                groups.setdefault((cell["device"], cell["locale"], cell["selection_group"]), []).append(cell)

        for (_dev, _loc, _g), members in groups.items():
            winner = next((m for m in members if m["status"] == "ok"), None)
            if winner:
                for m in members:
                    if m is not winner and m["status"] != "ok":
                        m["status"] = "not_selected"
                        m["selected_by"] = winner["asset_id"]
                        m["_gap"] = ""
            else:
                parts = []
                for m in members:
                    if m["status"] == "missing":
                        parts.append(f"{m['label']}缺失")
                    elif m["status"] == "insufficient":
                        parts.append(f"{m['label']}仅 {m['valid']} 张（需 {m['count']['min']}~{m['count']['max']}）")
                    elif m["status"] == "invalid":
                        parts.append(f"{m['label']}有不合格项")
                group_gap = (f"{LOCALE_LABEL.get(members[0]['locale'], members[0]['locale'])} "
                             f"{spec.get_device(members[0]['device']).get('label', {}).get('zh', members[0]['device'])} "
                             f"端截图需横屏或竖屏满足其一：" + "；".join(parts))
                for m in members:
                    m["_gap"] = ""
                members[0]["_gap"] = group_gap

    gaps = [c["_gap"] for c in cells if c.get("_gap")]
    summary = {}
    for c in cells:
        summary[c["status"]] = summary.get(c["status"], 0) + 1

    return {
        "devices": devices, "locales": locales,
        "matrix": cells, "gaps": gaps, "direction_issues": direction_issues,
        "summary": summary, "selection_mode": selection_mode,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="scan_assets.py", description="素材矩阵与缺口扫描")
    parser.add_argument("--devices", required=True, help="逗号分隔，如 phone,tablet,pc")
    parser.add_argument("--locales", required=True, help="逗号分隔，如 zh,en")
    parser.add_argument("--manifest", default=None)
    parser.add_argument("--scan-dir", default=None)
    parser.add_argument("--selection", default=None, choices=["both", "either"],
                        help="截图横竖口径：both=横竖都必传（需求默认）；either=二选一")
    args = parser.parse_args(argv)

    devices = [d.strip() for d in args.devices.split(",") if d.strip()]
    locales = [l.strip() for l in args.locales.split(",") if l.strip()]
    if not devices:
        print("ERROR: --devices 不能为空", file=sys.stderr)
        return 2
    if not locales:
        print("ERROR: --locales 不能为空（逗号分隔，如 zh,en）", file=sys.stderr)
        return 2

    try:
        for d in devices:
            spec.get_device(d)
        report = scan(devices, locales, args.manifest, args.scan_dir, args.selection)
    except (spec.SpecError, FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 扫描失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2))
    bad = ("missing", "insufficient", "invalid", "over")
    has_gap = any(c["status"] in bad for c in report["matrix"])
    return 2 if has_gap else (1 if report["direction_issues"] else 0)


if __name__ == "__main__":
    sys.exit(main())