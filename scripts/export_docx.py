#!/usr/bin/env python3
"""export_docx.py — 文案导出为 Word（可选输出格式）。

依赖 python-docx。当用户选择「Markdown + Word」时调用。

用法:
    python export_docx.py --input copy.json --output 文案.docx [--title "记账应用上架文案"]

输入 JSON 与 build_workshop.py 的 copy 段兼容：
    {"title": "...",
     "copy": [{"kind": "short_description", "locale": "zh", "text": "...", "note": "..."}]}

输出 stdout JSON。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LABELS = {
    "short_description": "一句话简介",
    "app_description": "应用介绍",
    "release_notes": "版本特性与测试说明",
}


def export(input_path: str, output_path: str, title: str | None) -> dict:
    try:
        from docx import Document
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("缺少 python-docx，无法导出 Word") from exc

    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"输入不存在: {input_path}")
    with open(src, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    doc = Document()
    doc.add_heading(title or data.get("title", "上架文案"), level=0)

    for item in data.get("copy", []):
        kind = item.get("kind", "")
        loc = item.get("locale") or item.get("site") or ""
        head = f"{LABELS.get(kind, kind)}" + (f"（{loc}）" if loc else "")
        doc.add_heading(head, level=1)
        doc.add_paragraph(str(item.get("text", "")))
        if item.get("note"):
            p = doc.add_paragraph(f"审核自查：{item['note']}")
            p.runs[0].italic = True

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return {"output": str(out), "sections": len(data.get("copy", []))}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="export_docx.py", description="文案导出 Word")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--title", default=None)
    args = parser.parse_args(argv)

    try:
        result = export(args.input, args.output, args.title)
    except (FileNotFoundError, json.JSONDecodeError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 导出失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())