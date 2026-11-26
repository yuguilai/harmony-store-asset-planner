#!/usr/bin/env python3
"""check_copy.py — 上架文案与元信息硬校验。

核心价值：把"17 字符上限""介绍至少 100 字"这类硬约束从"提示词里靠模型自觉"变成"脚本真拦"。

支持的 kind：
    short_description  一句话简介（zh ≤17 / en ≤80）
    app_description    应用介绍（100 ≤ 字符 ≤ 8000）
    release_notes      版本特性与测试说明（大陆 ≤500 / 非大陆 ≤1000）
    app_name           应用名称（≤64，禁止特殊字符）
    keywords           关键词（3–5 个，每个 ≤10 字符，逗号分隔）

用法:
    python check_copy.py --kind short_description --locale zh --text "鸿蒙高效记账"
    python check_copy.py --kind app_description --text "..."
    python check_copy.py --kind keywords --text "低碳,环保,碳足迹"
    python check_copy.py --batch copy.json
    echo '{"kind":"app_description","text":"..."}' | python check_copy.py --stdin

输出 stdout JSON；退出码 0=通过, 1=仅告警, 2=有超限/错误。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec  # noqa: E402

GIMMICK_WORDS = [
    "最好的", "最强", "第一名", "唯一", "全球领先", "行业领先", "顶尖",
    "一站式", "全能", "万能", "神器", "必备", "海量", "无限", "极致",
    "高效便捷", "轻松搞定", "一键搞定", "免费畅玩", "史上最",
]

ALLOWED_KINDS = ("short_description", "app_description", "release_notes", "app_name", "keywords")


def count_chars(text: str) -> int:
    """按 Unicode 码点计数（trim 首尾空白）。"""
    return len(text.strip())


def _split_keywords(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,，;；、]", text) if x.strip()]


def _validate(kind: str, text, locale: str | None = None, site: str | None = None) -> dict:
    result = {"kind": kind, "locale": locale, "site": site, "issues": [], "warnings": []}
    raw = text if isinstance(text, str) else ""

    if raw.strip() == "":
        result.update(char_count=0, limit=None, ok=False)
        result["issues"].append("文案为空")
        return result

    limits = spec.load_specs()["text_limits"]
    if kind not in limits:
        result.update(char_count=count_chars(raw), limit=None, ok=False)
        result["issues"].append(f"未知 kind: {kind}")
        return result
    entry = limits[kind]

    # 关键词：数量 + 每个长度
    if kind == "keywords":
        items = _split_keywords(raw)
        min_n, max_n = entry["min"], entry["max"]
        each_max = entry["max_chars_each"]
        result.update(char_count=len(raw), limit=f"{min_n}-{max_n} 个", keywords=items, ok=True)
        if not (min_n <= len(items) <= max_n):
            result["ok"] = False
            result["issues"].append(f"关键词数量 {len(items)} 个，应为 {min_n}-{max_n} 个")
        for kw in items:
            if count_chars(kw) > each_max:
                result["ok"] = False
                result["issues"].append(f"关键词“{kw}”超过 {each_max} 字符")
        return result

    # 普通文本类：确定上下限
    if kind == "short_description":
        if locale not in ("zh", "en"):
            result.update(char_count=count_chars(raw), limit=None, ok=False)
            result["issues"].append("short_description 需要 locale 为 zh 或 en")
            return result
        limit, min_c = entry[locale]["max_chars"], 0
    elif kind == "app_description":
        limit, min_c = entry["max_chars"], entry.get("min_chars", 0)
    elif kind == "release_notes":
        site_eff = site or entry.get("default_site", "chinese_mainland")
        if site is None:
            result["warnings"].append(f"未指定 site，按 {site_eff} 校验（大陆 ≤500 / 非大陆 ≤1000）")
        if site_eff not in ("chinese_mainland", "non_chinese_mainland"):
            result.update(char_count=count_chars(raw), limit=None, ok=False)
            result["issues"].append(f"未知 site: {site_eff}")
            return result
        limit, min_c = entry[site_eff]["max_chars"], 0
        result["site"] = site_eff
    elif kind == "app_name":
        limit, min_c = entry["max_chars"], 1
        forbidden = entry.get("forbidden_chars", "")
        bad = [ch for ch in forbidden if ch in raw]
        if bad:
            result["issues"].append(f"应用名称含非法字符：{''.join(bad)}")
    else:
        result.update(char_count=count_chars(raw), limit=None, ok=False)
        result["issues"].append(f"未知 kind: {kind}")
        return result

    n = count_chars(raw)
    result.update(char_count=n, limit=limit)
    ok = True
    if n > limit:
        ok = False
        result["issues"].append(f"超出 {limit} 字符上限：当前 {n} 字符，需删减 {n - limit} 个字符")
    if min_c and n < min_c:
        ok = False
        result["issues"].append(f"低于 {min_c} 字符下限：当前 {n} 字符，需补充 {min_c - n} 个字符")
    result["ok"] = ok and not result["issues"]

    for word in GIMMICK_WORDS:
        if word in raw:
            result["warnings"].append(f"含通用套话“{word}”，可能触发同质化判定，建议替换为具体卖点")
    return result


def check_batch(records: list[dict]) -> dict:
    results = []
    status = "pass"
    for rec in records:
        kind = rec.get("kind")
        if kind not in ALLOWED_KINDS:
            results.append({"kind": kind, "ok": False, "issues": [f"未知 kind: {kind}"], "warnings": []})
            status = "fail"
            continue
        res = _validate(kind, rec.get("text", ""), rec.get("locale"), rec.get("site"))
        results.append(res)
        if res["issues"]:
            status = "fail"
        elif res["warnings"] and status == "pass":
            status = "warn"
    return {"status": status, "results": results}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="check_copy.py", description="上架文案与元信息硬校验")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--text", help="单条文本")
    src.add_argument("--batch", help="批量 JSON 文件路径")
    src.add_argument("--stdin", action="store_true", help="从 stdin 读取")
    parser.add_argument("--kind", help="文案类型（配合 --text）")
    parser.add_argument("--locale", default=None, help="zh / en")
    parser.add_argument("--site", default=None, help="chinese_mainland / non_chinese_mainland")
    args = parser.parse_args(argv)

    try:
        if args.text is not None:
            if not args.kind:
                print("ERROR: --text 需要同时指定 --kind", file=sys.stderr)
                return 2
            report = check_batch([{"kind": args.kind, "text": args.text,
                                   "locale": args.locale, "site": args.site}])
        elif args.stdin:
            data = json.loads(sys.stdin.read())
            records = data if isinstance(data, list) else [data]
            report = check_batch(records)
        else:
            path = Path(args.batch)
            if not path.exists():
                print(f"ERROR: 批量文件不存在: {path}", file=sys.stderr)
                return 2
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            records = data if isinstance(data, list) else [data]
            report = check_batch(records)
    except json.JSONDecodeError as exc:
        print(f"ERROR: JSON 解析失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return {"pass": 0, "warn": 1, "fail": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())