#!/usr/bin/env python3
"""deliver.py — 组装交付包（上架信息.md + images/）。

默认交付形态（最简）：
    <out>/
    ├── 上架信息.md
    ├── images/
    │   ├── 详情图-01.png
    │   ├── 应用图标-216.png
    │   └── ...
    └── 文案.docx              可选（--docx）

多设备时分文件夹（开发者要求时加 --by-device）：
    images/{手机,平板,PC,手表}/...

用法:
    python deliver.py --manifest deliver.json --out-dir 交付包 [--by-device] [--docx]

deliver.json:
{
  "listing": {                      // 直接传给 build_listing_doc
    "app_name": "碳迹", "version": "1.0.0", "version_type": "formal", "language": "zh",
    "fields": { "app_name": "...", "short_description": "...", "app_description": "...",
                "keywords": ["..."], "category": "...", "tags": ["..."],
                "test_notes": "...", "release_notes": "..." },
    "sources": {"tags": "待核实：以 AGC 后台标签库为准", "dimensions": "待核实：以 AGC 后台为准"}
  },
  "assets": [
    {"path": "/abs/详情图-01.png", "filename": "详情图-01.png", "label": "一句话记好碳账",
     "device": "手机", "kind": "screenshot", "spec": "1080×1920"}
  ]
}
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_listing_doc  # noqa: E402

DEVICE_DIR = {
    "phone": "手机", "手机": "手机", "tablet": "平板", "平板": "平板",
    "pc": "PC", "PC": "PC", "watch": "手表", "手表": "手表",
    "universal": "通用", "通用": "通用",
}


def _device_dir(device: str) -> str:
    key = (device or "").strip()
    return DEVICE_DIR.get(key) or DEVICE_DIR.get(key.lower()) or "通用"


def build(manifest_path: str, out_dir: str, by_device: bool = False,
          with_docx: bool = False) -> dict:
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)

    copied = []
    for asset in manifest.get("assets", []):
        src = Path(asset["path"])
        if not src.exists():
            raise FileNotFoundError(f"素材不存在: {src}")
        filename = asset.get("filename") or src.name
        if by_device:
            rel = Path(_device_dir(asset.get("device"))) / filename
        else:
            rel = Path(filename)
        dst = images / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append({**asset, "filename": filename, "rel": (Path("images") / rel).as_posix()})

    listing = manifest.get("listing") or {}
    listing["assets"] = [{"filename": a["filename"], "label": a.get("label", ""),
                          "device": _device_dir(a.get("device")),
                          "spec": a.get("spec", "")} for a in copied]

    md, result = build_listing_doc.build(listing)
    md_path = out / "上架信息.md"
    md_path.write_text(md, encoding="utf-8")

    docx_path = None
    if with_docx:
        from docx import Document
        fields = listing.get("fields") or {}
        doc = Document()
        doc.add_heading(f"{listing.get('app_name') or fields.get('app_name') or '应用'} · 上架信息", level=0)
        for key in ("app_name", "short_description", "app_description", "keywords",
                    "category", "tags", "test_notes", "release_notes"):
            val = fields.get(key)
            if not val:
                continue
            if key in ("test_notes", "release_notes") and listing.get("version_type") != "test":
                continue
            doc.add_heading(build_listing_doc.LABELS.get(key, key), level=1)
            doc.add_paragraph("、".join(val) if isinstance(val, list) else str(val))
        docx_path = out / "文案.docx"
        doc.save(str(docx_path))

    return {
        "out_dir": str(out), "images_dir": str(images),
        "readme": str(md_path), "docx": str(docx_path) if docx_path else None,
        "image_count": len(copied), "by_device": by_device,
        "status": result["status"], "issues": result["issues"], "warnings": result["warnings"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="deliver.py", description="组装交付包（上架信息.md + images/）")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out-dir", required=True, dest="out_dir")
    parser.add_argument("--by-device", action="store_true", dest="by_device",
                        help="按设备分文件夹（多设备商店图时使用）")
    parser.add_argument("--docx", action="store_true", help="同时导出 Word")
    args = parser.parse_args(argv)

    try:
        result = build(args.manifest, args.out_dir, args.by_device, args.docx)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"ERROR: 清单 JSON 解析失败: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 组装交付包失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"pass": 0, "warn": 1, "fail": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())