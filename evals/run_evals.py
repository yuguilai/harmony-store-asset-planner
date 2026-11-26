#!/usr/bin/env python3
"""run_evals.py — Skill 端到端回归测试。

从任意目录运行：
    python3 evals/run_evals.py

所有测试数据在临时目录生成（TEST DATA ONLY），与生产路径隔离。
退出码 0 表示全部通过。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_DIR / "scripts"

passed = 0
failed = 0


def _run(args):
    return subprocess.run([sys.executable] + args, capture_output=True, text=True, encoding="utf-8")


def check(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name} :: {str(detail)[:200]}")


def _ui_shot(path, w, h, base):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (w, h), base)
    d = ImageDraw.Draw(img)
    d.rectangle([int(w * 0.08), int(h * 0.08), int(w * 0.92), int(h * 0.30)], fill=(235, 241, 250))
    d.rectangle([int(w * 0.08), int(h * 0.36), int(w * 0.92), int(h * 0.58)], fill=(210, 224, 240))
    d.rectangle([int(w * 0.08), int(h * 0.64), int(w * 0.92), int(h * 0.86)], fill=(180, 200, 225))
    for i in range(4):
        d.rectangle([int(w * 0.12), int(h * (0.40 + i * 0.05)),
                     int(w * (0.55 + i * 0.08)), int(h * (0.42 + i * 0.05))], fill=(60, 90, 140))
    img.save(path)


def make_images(tmp):
    from PIL import Image, ImageDraw
    p = tmp / "phone" / "landscape"
    p.mkdir(parents=True, exist_ok=True)
    _ui_shot(p / "a.png", 1920, 1080, (30, 120, 200))
    _ui_shot(p / "b.png", 1920, 1080, (40, 130, 210))
    _ui_shot(p / "c.png", 1920, 1080, (50, 140, 220))

    pt = tmp / "phone" / "portrait"
    pt.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        _ui_shot(pt / f"p{i}.png", 1080, 1920, (20 + i * 5, 60, 120))

    icon = tmp / "icon"
    icon.mkdir(exist_ok=True)
    Image.new("RGB", (1024, 1024), (30, 120, 200)).save(icon / "opaque.png")
    shot = tmp / "shot.png"
    _ui_shot(shot, 1080, 1920, (20, 60, 120))
    shot_debug = tmp / "debug_shot.png"
    _ui_shot(shot_debug, 1080, 1920, (20, 60, 120))

    ratio_916 = tmp / "ratio_916.png"
    _ui_shot(ratio_916, 1440, 2560, (25, 70, 130))
    ratio_native = tmp / "ratio_native.png"
    _ui_shot(ratio_native, 1320, 2848, (25, 70, 130))

    blank = Image.new("RGB", (1920, 1080), (255, 255, 255))
    ImageDraw.Draw(blank).ellipse([760, 340, 1160, 740], fill=(255, 200, 80))
    blank_path = tmp / "blank.png"
    blank.save(blank_path)

    pure = tmp / "pure_white.png"
    Image.new("RGB", (1920, 1080), (255, 255, 255)).save(pure)

    minimal = Image.new("RGB", (1920, 1080), (12, 18, 32))
    ImageDraw.Draw(minimal).ellipse([760, 340, 1160, 740], fill=(43, 208, 102))
    minimal_path = tmp / "minimal.png"
    minimal.save(minimal_path)

    big = Image.frombytes("RGB", (1920, 1080), os.urandom(1920 * 1080 * 3))
    big_path = tmp / "big.png"
    big.save(big_path)

    fake = tmp / "fake.mp4"
    fake.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"\x00" * 16)

    grad_svg = tmp / "grad.svg"
    grad_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200">'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#2f6fed"/><stop offset="1" stop-color="#0a1327"/>'
        '</linearGradient></defs>'
        '<rect width="200" height="200" fill="url(#g)"/>'
        '<text x="100" y="120" text-anchor="middle" font-size="28" fill="#ffffff">记账</text>'
        '</svg>', encoding="utf-8")

    return {
        "land": [str(p / "a.png"), str(p / "b.png"), str(p / "c.png")],
        "portrait": [str(pt / f"p{i}.png") for i in range(3)],
        "icon_opaque": str(icon / "opaque.png"), "shot": str(shot),
        "shot_debug": str(shot_debug),
        "ratio_916": str(ratio_916), "ratio_native": str(ratio_native),
        "blank": str(blank_path), "pure_white": str(pure), "minimal": str(minimal_path),
        "big": str(big_path), "fake_mp4": str(fake), "grad_svg": str(grad_svg),
    }


def test_spec():
    print("\n[场景] 规格事实源")
    r = _run([str(SCRIPTS / "spec.py"), "limits", "--kind", "short_description", "--locale", "zh"])
    check("17 字符上限查询", r.returncode == 0 and '"max_chars": 17' in r.stdout)
    r = _run([str(SCRIPTS / "spec.py"), "asset", "--device", "watch", "--id", "icon"])
    check("手表图标要求透明背景", r.returncode == 0 and '"transparent_required": true' in r.stdout)
    r = _run([str(SCRIPTS / "spec.py"), "asset", "--device", "phone", "--id", "landscape"])
    check("截图体积上限=5MB 且用比例模型",
          r.returncode == 0 and '"max_size_mb": 5' in r.stdout and '"aspect_ratio": "16:9"' in r.stdout)
    r = _run([str(SCRIPTS / "spec.py"), "version"])
    check("规格溯源可查询", r.returncode == 0 and '"checked_at"' in r.stdout)


def test_copy():
    print("\n[场景] 文案与元信息硬校验")
    r = _run([str(SCRIPTS / "check_copy.py"), "--kind", "short_description",
              "--locale", "zh", "--text", "这是一条明显超过十七个字符上限的简介"])
    check("简介超限被拦截", r.returncode == 2 and '"ok": false' in r.stdout)
    r = _run([str(SCRIPTS / "check_copy.py"), "--kind", "short_description",
              "--locale", "zh", "--text", "鸿蒙记账"])
    check("简介合格通过", r.returncode == 0 and '"ok": true' in r.stdout)

    r = _run([str(SCRIPTS / "check_copy.py"), "--kind", "app_description", "--text", "这款应用很好用。"])
    check("介绍低于 100 字被拦", r.returncode == 2 and "下限" in r.stdout)

    r = _run([str(SCRIPTS / "check_copy.py"), "--kind", "app_name", "--text", "碳迹"])
    check("应用名称合格", r.returncode == 0)
    r = _run([str(SCRIPTS / "check_copy.py"), "--kind", "app_name", "--text", "碳迹<>"])
    check("应用名称含非法字符被拦", r.returncode == 2 and "非法字符" in r.stdout)

    r = _run([str(SCRIPTS / "check_copy.py"), "--kind", "keywords", "--text", "低碳,环保"])
    check("关键词数量不足被拦", r.returncode == 2 and "应为 3-5" in r.stdout)
    r = _run([str(SCRIPTS / "check_copy.py"), "--kind", "keywords", "--text", "低碳,环保,碳足迹,习惯养成"])
    check("关键词合格", r.returncode == 0)

    r = _run([str(SCRIPTS / "check_copy.py"), "--kind", "release_notes", "--text", "测试版说明"])
    check("release_notes 缺省站点告警", r.returncode == 1 and "chinese_mainland" in r.stdout)


def test_scan(files, tmp):
    print("\n[场景] 缺口扫描 / 横竖口径")
    m1 = tmp / "m1.json"
    m1.write_text(json.dumps({"items": [
        {"device": "phone", "asset_id": "portrait", "locale": "zh", "files": files["portrait"]},
    ]}), encoding="utf-8")
    r = _run([str(SCRIPTS / "scan_assets.py"), "--devices", "phone", "--locales", "zh",
              "--manifest", str(m1)])
    d = json.loads(r.stdout)
    gaps = " ".join(d["gaps"])
    check("默认 both：只给竖屏仍报横屏缺失",
          "横向截图" in gaps and "缺失" in gaps and d["selection_mode"] == "both", gaps[:200])

    r = _run([str(SCRIPTS / "scan_assets.py"), "--devices", "phone", "--locales", "zh",
              "--manifest", str(m1), "--selection", "either"])
    d = json.loads(r.stdout)
    gaps = " ".join(d["gaps"])
    check("either：竖屏满足后不再报横屏缺失",
          "横向截图" not in gaps and "横屏或竖屏满足其一" not in gaps, gaps[:200])

    m2 = tmp / "m2.json"
    m2.write_text(json.dumps({"items": [
        {"device": "phone", "asset_id": "landscape", "locale": "zh", "files": files["land"][:2]},
    ]}), encoding="utf-8")
    r = _run([str(SCRIPTS / "scan_assets.py"), "--devices", "phone", "--locales", "zh",
              "--manifest", str(m2), "--selection", "either"])
    d = json.loads(r.stdout)
    gaps2 = " ".join(d["gaps"])
    check("either：横竖均不满足时报组级缺口",
          r.returncode == 2 and "横屏或竖屏满足其一" in gaps2, gaps2[:200])
    r = _run([str(SCRIPTS / "scan_assets.py"), "--devices", "phone", "--locales", "zh",
              "--manifest", str(m2)])
    d = json.loads(r.stdout)
    gaps2 = " ".join(d["gaps"])
    check("both：横向不足与竖向缺失分别报",
          "横向截图" in gaps2 and "竖向截图" in gaps2, gaps2[:200])

    r = _run([str(SCRIPTS / "scan_assets.py"), "--devices", "phone", "--locales", ""])
    check("空 locales 报参数错误", r.returncode == 2 and "不能为空" in r.stderr)

    bad = tmp / "bad_manifest.json"
    bad.write_text(json.dumps({"items": [{"device": "phone"}]}), encoding="utf-8")
    r = _run([str(SCRIPTS / "scan_assets.py"), "--devices", "phone",
              "--locales", "zh", "--manifest", str(bad)])
    check("畸形 manifest 给结构化错误", r.returncode == 2 and "缺少字段" in r.stderr)


def test_asset_checks(files):
    print("\n[场景] 素材校验（比例 / 空白 / 极简 / debug / 超大 / 损坏）")
    r = _run([str(SCRIPTS / "asset_check.py"), "--file", files["ratio_916"],
              "--device", "phone", "--asset-id", "portrait"])
    check("9:16 真机比例通过(非推荐仅告警)", r.returncode == 1 and "非推荐尺寸" in r.stdout,
          r.stdout[:200])

    r = _run([str(SCRIPTS / "asset_check.py"), "--file", files["ratio_native"],
              "--device", "phone", "--asset-id", "portrait"])
    check("1320x2848 比例不符被拦", r.returncode == 2 and "不符合 9:16" in r.stdout,
          r.stdout[:250])

    r = _run([str(SCRIPTS / "asset_check.py"), "--file", files["pure_white"],
              "--device", "phone", "--asset-id", "landscape"])
    check("真空白图被拦", r.returncode == 2 and "疑似空白" in r.stdout, r.stdout[:200])

    r = _run([str(SCRIPTS / "asset_check.py"), "--file", files["minimal"],
              "--device", "phone", "--asset-id", "landscape"])
    check("极简设计(纯色底+12%圆)不误杀", r.returncode in (0, 1) and '"ok": true' in r.stdout,
          r.stdout[:200])

    r = _run([str(SCRIPTS / "asset_check.py"), "--file", files["blank"],
              "--device", "phone", "--asset-id", "landscape"])
    check("小面积图形不硬失败(仅告警)", r.returncode in (0, 1) and '"ok": true' in r.stdout,
          r.stdout[:200])

    r = _run([str(SCRIPTS / "asset_check.py"), "--file", files["shot_debug"],
              "--device", "phone", "--asset-id", "portrait"])
    check("文件名含 debug 给出告警", "调试/测试" in r.stdout, r.stdout[:200])

    r = _run([str(SCRIPTS / "asset_check.py"), "--file", files["big"],
              "--device", "phone", "--asset-id", "landscape"])
    check("超 5MB 截图被拦", r.returncode == 2 and "超过上限" in r.stdout)

    r = _run([str(SCRIPTS / "asset_check.py"), "--file", files["fake_mp4"],
              "--device", "phone", "--asset-id", "video"])
    check("损坏视频被拦", r.returncode == 2 and "损坏" in r.stdout)


def test_icon(tmp):
    print("\n[场景] 图标生成（透明硬校验 + 失败不残留）")
    out = tmp / "icon_out"
    flat = tmp / "flat.svg"
    flat.write_text('<svg viewBox="0 0 100 100"><rect width="100" height="100" fill="#2f6fed"/></svg>',
                    encoding="utf-8")
    r = _run([str(SCRIPTS / "gen_icon.py"), "--svg", str(flat), "--name", "图标",
              "--workspace", str(out), "--device", "watch"])
    check("不透明图标被拦(退出码2)", r.returncode == 2 and "透明背景" in r.stdout)
    residue = sorted(p for p in out.rglob("*") if p.is_file()) if out.exists() else []
    check("失败不残留文件", not residue, f"残留: {residue}")

    ok_svg = tmp / "round.svg"
    ok_svg.write_text('<svg viewBox="0 0 100 100"><rect width="100" height="100" rx="24" fill="#2f6fed"/></svg>',
                      encoding="utf-8")
    r = _run([str(SCRIPTS / "gen_icon.py"), "--svg", str(ok_svg), "--name", "图标",
              "--workspace", str(out), "--device", "watch"])
    ver = json.loads(r.stdout).get("version") if r.returncode == 0 else None
    check("失败后重做版本号为 1", r.returncode == 0 and ver == 1, r.stdout[:200])


def test_showcase(files, tmp):
    print("\n[场景] 展示图（默认一图一截图 / 文案绑定 / 拼贴）")
    out = tmp / "out"
    copy_json = tmp / "copy.json"
    copy_json.write_text(json.dumps({
        "01": {"title": "一眼看清账目明细", "subtitle": "完全离线的碳生活管家", "badge": "纯离线"},
        "02": {"title": "数据看板"},
    }, ensure_ascii=False), encoding="utf-8")

    r = _run([str(SCRIPTS / "compose_showcase.py"), "--inputs", ",".join(files["land"]),
              "--device", "phone", "--asset-id", "landscape", "--name", "横版",
              "--names", "小迹,看板,科普", "--copy", str(copy_json), "--workspace", str(out)])
    d = json.loads(r.stdout) if r.returncode == 0 else {}
    check("默认一图一截图（3 输入 → 3 张）", d.get("mode") == "per-screenshot" and d.get("count") == 3,
          r.stderr[:200])
    items = d.get("items", [])
    check("三张画布均为 1920x1080",
          all(i["canvas"] == {"width": 1920, "height": 1080} for i in items) and len(items) == 3)
    check("文案绑定生效（第一张有字体）", bool(items and items[0].get("font")))
    if items and items[0].get("outputs", {}).get("png"):
        from PIL import Image
        im = Image.open(items[0]["outputs"]["png"]).convert("RGB")
        w, h = im.size
        colors = im.crop((0, h - 200, w, h)).getcolors(maxcolors=w * 200)
        check("标题区域非空白", colors is not None and len(colors) > 3)

    r = _run([str(SCRIPTS / "compose_showcase.py"), "--inputs", ",".join(files["land"]),
              "--device", "phone", "--asset-id", "landscape", "--name", "拼贴",
              "--mode", "collage", "--strategy", "row", "--workspace", str(out)])
    c = json.loads(r.stdout) if r.returncode == 0 else {}
    filled = (sum(p["w"] for p in c.get("place", [])) / c.get("canvas", {}).get("width", 1)) if c else 0
    check("拼贴模式横排填充 >60%", c.get("strategy") == "row" and filled > 0.6,
          f"strategy={c.get('strategy')} filled={filled:.2f}")


def test_render_design(tmp):
    print("\n[场景] AI 设计稿渲染（render_design）")
    design = tmp / "design.svg"
    design.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 1920">'
        '<rect width="1080" height="1920" fill="#0B1220"/>'
        '<rect x="120" y="300" width="840" height="900" rx="40" fill="#2BD066" fill-opacity="0.2"/>'
        '<text x="540" y="1400" text-anchor="middle" font-family="Noto Sans CJK SC" '
        'font-size="80" fill="#ffffff">设计稿</text></svg>', encoding="utf-8")
    out = tmp / "design_out"
    r = _run([str(SCRIPTS / "render_design.py"), "--design", str(design),
              "--device", "phone", "--asset-id", "portrait", "--name", "设计图",
              "--workspace", str(out)])
    ok = r.returncode == 0
    d = json.loads(r.stdout) if ok else {}
    png = Path(d.get("outputs", {}).get("png", "")) if ok else None
    size_ok = False
    if png and png.exists():
        from PIL import Image
        size_ok = Image.open(png).size == (1080, 1920)
    check("设计稿渲染为 1080x1920 且自检通过",
          ok and size_ok and d.get("status") == "success", r.stderr[:200])
    check("SVG 设计稿同时输出矢量源", bool(d.get("outputs", {}).get("svg")))

    # 画布比例不符必须拦截（1080x1080 当 1080x1920）
    square = tmp / "square_design.svg"
    square.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 1080">'
                      '<rect width="1080" height="1080" fill="#0B1220"/>'
                      '<circle cx="540" cy="540" r="300" fill="#2BD066"/></svg>', encoding="utf-8")
    r = _run([str(SCRIPTS / "render_design.py"), "--design", str(square),
              "--device", "phone", "--asset-id", "portrait", "--name", "方形设计",
              "--workspace", str(out)])
    check("设计稿比例不符被拦(退出码2)", r.returncode == 2 and "不符" in r.stderr,
          r.stderr[:200])

    blank = tmp / "blank_design.svg"
    blank.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 1920">'
                     '<rect width="1080" height="1920" fill="#ffffff"/></svg>', encoding="utf-8")
    r = _run([str(SCRIPTS / "render_design.py"), "--design", str(blank),
              "--device", "phone", "--asset-id", "portrait", "--name", "空白设计",
              "--workspace", str(out)])
    check("空白设计稿被拦(退出码2)", r.returncode == 2 and "疑似空白" in r.stdout, r.stdout[:200])


def test_listing_doc(tmp):
    print("\n[场景] 上架信息文档（正式 / 测试）")
    base = {
        "app_name": "演示应用", "version": "1.0.0", "version_type": "formal", "language": "zh",
        "fields": {"app_name": "演示应用", "short_description": "一句话",
                   "app_description": "这是一段演示用的应用介绍文字。" * 10,
                   "keywords": ["低碳", "环保", "碳足迹"], "category": "工具",
                   "tags": ["AI", "工具", "备忘录"], "primary_tag": "AI"},
        "sources": {"tags": "待核实：以 AGC 后台标签库为准"},
    }
    p = tmp / "listing-formal.json"
    p.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    out = tmp / "上架信息.md"
    r = _run([str(SCRIPTS / "build_listing_doc.py"), "--input", str(p), "--out", str(out)])
    text = out.read_text(encoding="utf-8") if out.exists() else ""
    check("正式版不含测试说明/新版本特性",
          r.returncode == 0 and "测试说明" not in text and "新版本特性" not in text
          and "待核实" in text, text[:200])

    test = json.loads(json.dumps(base))
    test["version_type"] = "test"
    test["fields"]["test_notes"] = "测试说明内容"
    test["fields"]["release_notes"] = "新版本特性内容"
    p2 = tmp / "listing-test.json"
    p2.write_text(json.dumps(test, ensure_ascii=False), encoding="utf-8")
    out2 = tmp / "上架信息-测试.md"
    r = _run([str(SCRIPTS / "build_listing_doc.py"), "--input", str(p2), "--out", str(out2)])
    text2 = out2.read_text(encoding="utf-8") if out2.exists() else ""
    check("测试版含测试说明与新版本特性",
          r.returncode == 0 and "测试说明" in text2 and "新版本特性" in text2, text2[:200])

    bad = json.loads(json.dumps(base))
    bad["fields"]["short_description"] = "这是一条明显超过十七个字符上限的简介"
    p3 = tmp / "listing-bad.json"
    p3.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    r = _run([str(SCRIPTS / "build_listing_doc.py"), "--input", str(p3), "--out", str(tmp / "bad.md")])
    check("简介超限被拦(退出码2)", r.returncode == 2 and "超出 17" in r.stdout, r.stdout[:200])

    bad2 = json.loads(json.dumps(base))
    bad2["fields"]["primary_tag"] = "记账"
    p4 = tmp / "listing-badtag.json"
    p4.write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
    r = _run([str(SCRIPTS / "build_listing_doc.py"), "--input", str(p4), "--out", str(tmp / "badtag.md")])
    check("主标签与分类不匹配被拦", r.returncode == 2 and "主标签" in r.stdout, r.stdout[:200])


def test_deliver(files, tmp):
    print("\n[场景] 交付包（images/ + 上架信息.md）")
    manifest = tmp / "deliver.json"
    manifest.write_text(json.dumps({
        "listing": {
            "app_name": "演示应用", "version": "1.0.0", "version_type": "formal", "language": "zh",
            "fields": {"app_name": "演示应用", "short_description": "一句话",
                       "app_description": "这是一段演示用的应用介绍文字。" * 10,
                       "keywords": ["低碳", "环保", "碳足迹"], "category": "工具",
                       "tags": ["AI", "工具"], "primary_tag": "AI"},
            "sources": {"tags": "待核实：以 AGC 后台标签库为准"}},
        "assets": [{"path": files["shot"], "filename": "详情图-01.png", "label": "首页",
                    "device": "phone", "kind": "screenshot", "spec": "1080×1920"}],
    }, ensure_ascii=False), encoding="utf-8")
    out = tmp / "delivery"
    r = _run([str(SCRIPTS / "deliver.py"), "--manifest", str(manifest), "--out-dir", str(out)])
    md = out / "上架信息.md"
    img = out / "images" / "详情图-01.png"
    text = md.read_text(encoding="utf-8") if md.exists() else ""
    check("交付含 images/ 与 上架信息.md",
          r.returncode == 0 and img.exists() and md.exists(), r.stderr[:200])
    check("上架信息含分类/标签/待核实",
          all(k in text for k in ("分类", "标签", "待核实")), text[:300])


def test_fallback(files, tmp):
    print("\n[场景] 降级渲染（渐变 + 文字）")
    out_png = tmp / "grad_fallback.png"
    r = _run([str(SCRIPTS / "svg_render.py"), "--svg", files["grad_svg"],
              "--out", str(out_png), "--width", "256", "--height", "256", "--engine", "fallback"])
    ok = r.returncode == 0
    d = json.loads(r.stdout) if ok else {}
    no_text_warn = "不支持的元素 <text>" not in " ".join(d.get("warnings", []))
    sys.path.insert(0, str(SCRIPTS))
    import asset_check
    ratio = asset_check._content_stats(str(out_png))[0] if ok and out_png.exists() else 0
    check("fallback 保留渐变/文字", ok and no_text_warn and ratio > 0.15, f"ratio={ratio:.2f}")


def test_name_guard(tmp):
    print("\n[场景] 路径穿越防护")
    r = _run([str(SCRIPTS / "versioning.py"), "--workspace", str(tmp / "vg"),
              "--name", "../逃逸", "--action", "allocate", "--exts", "png"])
    check("--name '../x' 被拒绝", r.returncode == 2, r.stderr[:200])
    r = _run([str(SCRIPTS / "versioning.py"), "--workspace", str(tmp / "vg"),
              "--name", "C:/Windows/Temp/evil", "--action", "allocate", "--exts", "png"])
    check("绝对路径名被拒绝", r.returncode == 2)
    r = _run([str(SCRIPTS / "versioning.py"), "--workspace", str(tmp / "vg"),
              "--name", "CON", "--action", "allocate", "--exts", "png"])
    check("Windows 保留名被拒绝", r.returncode == 2)


def test_workshop(files, tmp):
    print("\n[场景] 离线工坊")
    src = tmp / "workshop.json"
    src.write_text(json.dumps({"title": "测试工坊",
                               "copy": [{"kind": "short_description", "locale": "zh", "text": "鸿蒙记账"}],
                               "assets": [{"label": "主页", "path": files["shot"]}]}),
                   encoding="utf-8")
    out = tmp / "workshop"
    r = _run([str(SCRIPTS / "build_workshop.py"), "--input", str(src), "--out-dir", str(out)])
    index = out / "index.html"
    has_external = bool(re.search(r"https?://", index.read_text(encoding="utf-8"))) if index.exists() else True
    check("工坊生成且无外部地址", r.returncode == 0 and index.exists() and not has_external)


def test_poster(files, tmp):
    print("\n[场景] 宣传海报")
    r = _run([str(SCRIPTS / "compose_poster.py"), "--inputs", files["shot"],
              "--preset", "portrait", "--name", "海报", "--workspace", str(tmp / "out")])
    check("海报生成(1080x1920)", r.returncode == 0 and '"width": 1080' in r.stdout)


def test_video(tmp):
    print("\n[场景] 宣传视频（独立，输出语义）")
    # 环境无可用 chromium（如系统缺 libatomic）时跳过，不计 FAIL
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            b.close()
    except Exception as exc:  # noqa: BLE001
        print(f"  [SKIP] 视频渲染（chromium 不可用：{str(exc)[:80]}）")
        return
    r = _run([str(SCRIPTS / "render_video.py"), "--name", "宣传片",
              "--workspace", str(tmp / "out"), "--duration", "15", "--fps", "24"])
    if r.returncode != 0:
        check("视频渲染", False, r.stderr[:200])
        return
    d = json.loads(r.stdout)
    webm = Path(d["outputs"]["webm"])
    mp4 = d["outputs"].get("mp4")
    import shutil as _sh
    has_ffmpeg = bool(_sh.which("ffmpeg"))
    if has_ffmpeg:
        check("有 ffmpeg 时输出 H.264 MP4", bool(mp4) and d["codec"].startswith("H.264"),
              d.get("note"))
    else:
        check("无 ffmpeg 时主输出 WebM 且不冒充 MP4",
              webm.exists() and webm.stat().st_size > 1024 and not mp4, d.get("note"))
        check("输出说明明确提示需转 H.264", "H.264" in d.get("note", ""))


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        print("TEST DATA ONLY — 临时目录:", tmp)
        files = make_images(tmp)
        test_spec()
        test_copy()
        test_scan(files, tmp)
        test_asset_checks(files)
        test_icon(tmp)
        test_showcase(files, tmp)
        test_render_design(tmp)
        test_listing_doc(tmp)
        test_deliver(files, tmp)
        test_fallback(files, tmp)
        test_name_guard(tmp)
        test_workshop(files, tmp)
        test_poster(files, tmp)
        test_video(tmp)

    print(f"\n{'=' * 50}\n结果: PASS={passed} FAIL={failed}\n{'=' * 50}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())