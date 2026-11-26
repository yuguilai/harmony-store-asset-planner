#!/usr/bin/env python3
"""build_listing_doc.py — 生成「上架信息」文档（正式版 / 测试版两套字段）。

设计原则：
    - 以开发者提供的信息为准，不编造。
    - 核心字段必填；可选字段开发者提供才列。
    - 正式上架：不输出「测试说明」「新版本特性」；测试版本申请：必须输出这两项。
    - 标签库 / 尺寸等不确定信息标注「待核实」，以 AGC 后台为准。

用法:
    python build_listing_doc.py --input listing.json --out 上架信息.md

listing.json:
{
  "app_name": "碳迹",
  "version": "1.0.0",
  "version_type": "formal",            // formal | test
  "language": "zh",                    // zh | en | zh-en
  "fields": {
    "app_name": "碳迹",
    "short_description": "说一句，碳有迹。",
    "app_description": "...",
    "keywords": ["低碳","环保","碳足迹"],
    "category": "工具 / 效率",
    "tags": ["低碳","环保"],
    "test_notes": "...",               // 仅 test
    "release_notes": "...",            // 仅 test
    "privacy_policy": "...",           // 可选
    "permissions": "...",              // 可选
    "supported_devices": "...",        // 可选
    "official_site": "...",            // 可选
    "support_email": "...",            // 可选
    "age_rating": "..."                // 可选
  },
  "sources": {"tags": "待核实：以 AGC 后台标签库为准", "dimensions": "待核实：以 AGC 后台为准"},
  "assets": [{"filename": "详情图-01.png", "label": "一句话记好碳账", "device": "手机", "spec": "1080×1920"}]
}

输出 stdout JSON；退出码 0=通过, 1=有告警, 2=有缺失/超限。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_copy  # noqa: E402

REQUIRED = ("app_name", "short_description", "app_description", "keywords")
OPTIONAL = ("privacy_policy", "permissions", "supported_devices", "official_site",
            "support_email", "age_rating")
TEST_ONLY = ("test_notes", "release_notes")

LABELS = {
    "app_name": "应用名称",
    "short_description": "一句话简介",
    "app_description": "应用介绍",
    "keywords": "关键词",
    "category": "分类",
    "tags": "标签",
    "test_notes": "测试说明",
    "release_notes": "新版本特性",
    "privacy_policy": "隐私政策",
    "permissions": "权限说明",
    "supported_devices": "支持设备",
    "official_site": "官网",
    "support_email": "客服邮箱",
    "age_rating": "年龄分级",
}

CATEGORIES_FILE = Path(__file__).resolve().parent.parent / "assets" / "spec" / "app_categories.json"


def load_categories() -> dict:
    if not CATEGORIES_FILE.exists():
        return {"categories": {}, "game_types": [], "rules": {}}
    return json.loads(CATEGORIES_FILE.read_text(encoding="utf-8"))


def _validate_category(fields: dict) -> tuple[list, list]:
    data = load_categories()
    cats = data.get("categories", {})
    rules = data.get("rules", {})
    issues, warnings = [], []
    cat = fields.get("category")
    tags = fields.get("tags") or []
    primary = fields.get("primary_tag")

    if cat and cats and cat not in cats:
        issues.append(f"分类「{cat}」不在官方 26 个二级分类中")
    max_tags = rules.get("max_tags", 5)
    if len(tags) > max_tags:
        issues.append(f"标签最多 {max_tags} 个，当前 {len(tags)} 个")
    if tags:
        if rules.get("primary_tag_required", True) and not primary:
            issues.append("必须指定一个主标签（primary_tag）")
        elif primary and primary not in tags:
            issues.append(f"主标签「{primary}」不在所选标签中")
        elif primary and cat in cats and primary not in cats[cat]:
            issues.append(f"主标签「{primary}」与二级分类「{cat}」不匹配")
        for t in tags:
            if cat in cats and t not in cats[cat]:
                warnings.append(f"标签「{t}」不在分类「{cat}」的官方标签列表，请核实")
    gt = fields.get("game_type")
    if gt and gt not in data.get("game_types", []):
        issues.append(f"游戏类型「{gt}」需为 {data.get('game_types')}")
    return issues, warnings


def _validate_field(key: str, value, lang: str) -> dict:
    if key == "short_description":
        return check_copy._validate("short_description", value, locale="en" if lang == "en" else "zh")
    if key == "app_description":
        return check_copy._validate("app_description", value)
    if key == "app_name":
        return check_copy._validate("app_name", value)
    if key == "keywords":
        return check_copy._validate("keywords", ",".join(value) if isinstance(value, list) else str(value))
    return {"ok": True, "issues": [], "warnings": []}


def build(listing: dict) -> tuple[str, dict]:
    fields = listing.get("fields") or {}
    version_type = listing.get("version_type", "formal")
    lang = listing.get("language", "zh")
    app_name = listing.get("app_name") or fields.get("app_name") or "应用"
    version = listing.get("version", "")
    sources = listing.get("sources") or {}

    issues, warnings = [], []
    for key in REQUIRED:
        if not fields.get(key):
            issues.append(f"缺少必填字段：{LABELS.get(key, key)}")
    if version_type not in ("formal", "test"):
        issues.append("version_type 必须是 formal 或 test")
    if version_type == "test":
        for key in TEST_ONLY:
            if not fields.get(key):
                issues.append(f"测试版本必须提供「{LABELS[key]}」")
    else:
        for key in TEST_ONLY:
            if fields.get(key):
                warnings.append(f"正式上架不需要「{LABELS[key]}」，已忽略")

    for key in ("app_name", "short_description", "app_description", "keywords"):
        if fields.get(key):
            res = _validate_field(key, fields[key], lang)
            issues.extend(res.get("issues", []))
            warnings.extend(res.get("warnings", []))

    cat_issues, cat_warnings = _validate_category(fields)
    issues.extend(cat_issues)
    warnings.extend(cat_warnings)

    md = [
        f"# {app_name} · 上架信息",
        "",
        f"- 版本类型：{'测试版本申请' if version_type == 'test' else '正式上架'}",
        f"- 应用版本：{version or '（未填写）'}",
        f"- 语言：{'英文' if lang == 'en' else ('中英双语' if lang == 'zh-en' else '中文')}",
        f"- 生成日期：{date.today().isoformat()}",
        "",
        "> 说明：核心字段可直接复制到 AGC；可选字段开发者提供才列；标注「待核实」的以 AGC 后台为准。",
        "",
        "## 一、核心信息（可直接复制）",
        "",
    ]

    for key in ("app_name", "short_description", "app_description"):
        if fields.get(key):
            md += [f"### {LABELS[key]}", "", str(fields[key]), ""]

    if fields.get("keywords"):
        md += ["### 关键词", "", "、".join(fields["keywords"]), ""]
    if fields.get("category"):
        md += ["### 分类", "", str(fields["category"]), ""]
    if fields.get("tags"):
        primary = fields.get("primary_tag")
        tag_text = "、".join(f"{t}（主标签）" if t == primary else t for t in fields["tags"])
        md += ["### 标签", "", tag_text, "",
               "> 规则：最多 5 个，必须设 1 个主标签且与二级分类匹配；手表端仅需分类、不设标签。", ""]
    if fields.get("game_type"):
        md += ["### 游戏类型", "", str(fields["game_type"]), ""]

    if version_type == "test":
        md += ["## 二、测试版本专用", ""]
        for key in TEST_ONLY:
            if fields.get(key):
                md += [f"### {LABELS[key]}", "", str(fields[key]), ""]

    provided_optional = [k for k in OPTIONAL if fields.get(k)]
    if provided_optional:
        md += ["## 三、可选信息（开发者提供）", ""]
        for key in provided_optional:
            md += [f"### {LABELS[key]}", "", str(fields[key]), ""]

    assets = listing.get("assets") or []
    if assets:
        md += ["## 四、素材清单", "", "| 文件 | 用途 | 设备 | 规格 |", "|---|---|---|---|"]
        for a in assets:
            md += [f"| `{a.get('filename', '')}` | {a.get('label', '')} | "
                   f"{a.get('device', '')} | {a.get('spec', '')} |"]
        md += [""]

    pending = [v for k, v in sources.items() if v and k != "tags"]
    if pending:
        md += ["## 五、待核实", ""]
        md += [f"- {p}" for p in pending]
        md += [""]

    return "\n".join(md), {"status": "fail" if issues else ("warn" if warnings else "pass"),
                           "issues": issues, "warnings": warnings}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="build_listing_doc.py", description="生成上架信息文档")
    parser.add_argument("--input", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    try:
        listing = json.loads(Path(args.input).read_text(encoding="utf-8"))
        md, result = build(listing)
    except json.JSONDecodeError as exc:
        print(f"ERROR: 输入 JSON 解析失败: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 生成失败: {exc}", file=sys.stderr)
        return 2

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(json.dumps({"out": str(out), **result}, ensure_ascii=False, indent=2))
    return {"pass": 0, "warn": 1, "fail": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())