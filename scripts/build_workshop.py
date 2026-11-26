#!/usr/bin/env python3
"""build_workshop.py — 生成纯离线 HTML 素材工坊。

把文案与素材预览内嵌为一个自包含页面：用户可在浏览器直接复制文案、
查看图片、把素材下载到本地，再拖到 AGC 上传页。

离线保证:
    - 不引入任何外部资源（无 CDN、无外链、无网络请求）
    - 素材以 data URI 内嵌
    - 脚本外置为同目录独立文件 workshop.js（相对引用，非网络请求）

用法:
    python build_workshop.py --input workshop.json --out-dir workshop_out

输入 JSON:
    {"title": "...",
     "copy": [{"kind": "short_description", "locale": "zh", "text": "...", "note": "对应功能: ..."}],
     "assets": [{"label": "手机-横向截图-1", "path": "/abs/a.png", "filename": "手机-横向截图-1.png"}]}

输出 stdout JSON（产物路径）。
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import mimetypes
import sys
from pathlib import Path

WORKSHOP_CSS = """body{font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;
margin:0;padding:24px;background:#f5f6f8;color:#1b1f24;}
h1{font-size:22px;margin:0 0 16px;}
h2{font-size:17px;margin:24px 0 12px;border-left:4px solid #2f6fed;padding-left:8px;}
.copy-item{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:12px 14px;margin:10px 0;}
.copy-item .kind{font-size:12px;background:#eef2ff;color:#2f6fed;border-radius:6px;padding:2px 8px;margin-right:8px;}
.copy-item .meta{font-size:12px;color:#6b7280;}
.copy-item .text{margin:10px 0;white-space:pre-wrap;line-height:1.5;}
.copy-item .note{font-size:12px;color:#8a6d00;background:#fff8e1;border-radius:6px;padding:6px 8px;}
button,.dl-btn{cursor:pointer;border:1px solid #2f6fed;background:#2f6fed;color:#fff;
border-radius:8px;padding:6px 14px;font-size:13px;text-decoration:none;display:inline-block;}
button:hover,.dl-btn:hover{opacity:.9;}
.assets{display:flex;flex-wrap:wrap;gap:16px;}
.asset-item{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:10px;width:260px;}
.asset-item img{width:100%;height:auto;border-radius:6px;background:
linear-gradient(45deg,#eee 25%,transparent 25%,transparent 75%,#eee 75%),
linear-gradient(45deg,#eee 25%,transparent 25%,transparent 75%,#eee 75%);
background-size:16px 16px;background-position:0 0,8px 8px;}
.asset-item figcaption{font-size:12px;color:#4b5563;margin:8px 0;}
"""

WORKSHOP_JS = """(function(){
  function copyText(text){
    if(navigator.clipboard && window.isSecureContext){
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function(resolve,reject){
      var ta=document.createElement('textarea');
      ta.value=text; ta.style.position='fixed'; ta.style.left='-9999px';
      document.body.appendChild(ta); ta.focus(); ta.select();
      try{ document.execCommand('copy'); resolve(); }catch(e){ reject(e); }
      document.body.removeChild(ta);
    });
  }
  document.addEventListener('click',function(e){
    var btn=e.target.closest('.copy-btn');
    if(!btn) return;
    var el=document.getElementById(btn.dataset.target);
    if(!el) return;
    var original=btn.textContent;
    copyText(el.textContent).then(function(){ btn.textContent='已复制'; })
      .catch(function(){ btn.textContent='复制失败'; })
      .then(function(){ setTimeout(function(){ btn.textContent=original; },1200); });
  });
})();
"""

HTML_HEAD = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="stylesheet" href="./workshop.css">
</head>
<body>
<h1>__TITLE__</h1>
<p style="font-size:13px;color:#6b7280;">纯离线素材工坊：复制文案、预览与下载素材，再从本地拖到 AGC 上传页。</p>
"""


def _data_uri(path: str) -> str:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"素材不存在: {path}")
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    with open(p, "rb") as fh:
        b64 = base64.b64encode(fh.read()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def build(input_path: str, out_dir: str) -> dict:
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"输入不存在: {input_path}")
    with open(src, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    title = data.get("title", "上架素材工坊")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    parts = [HTML_HEAD.replace("__TITLE__", html.escape(title))]

    parts.append('<section class="copy"><h2>文案</h2>')
    for i, item in enumerate(data.get("copy", [])):
        kind = html.escape(str(item.get("kind", "")))
        loc = html.escape(str(item.get("locale") or item.get("site") or ""))
        text = html.escape(str(item.get("text", "")))
        cid = f"copy-{i}"
        note = item.get("note")
        note_html = f'<div class="note">审核自查：{html.escape(str(note))}</div>' if note else ""
        parts.append(
            f'<article class="copy-item"><header><span class="kind">{kind}</span>'
            f'<span class="meta">{loc}</span></header>'
            f'<p class="text" id="{cid}">{text}</p>{note_html}'
            f'<button class="copy-btn" data-target="{cid}">复制</button></article>'
        )
    if not data.get("copy"):
        parts.append('<p style="color:#6b7280;">（本次无文案）</p>')
    parts.append("</section>")

    parts.append('<section class="assets"><h2>素材</h2><div class="assets">')
    for item in data.get("assets", []):
        label = html.escape(str(item.get("label", "")))
        fname = html.escape(str(item.get("filename") or Path(str(item.get("path", ""))).name))
        uri = _data_uri(item["path"])
        parts.append(
            f'<figure class="asset-item"><img src="{uri}" alt="{label}">'
            f'<figcaption>{label}</figcaption>'
            f'<a class="dl-btn" download="{fname}" href="{uri}">下载</a></figure>'
        )
    if not data.get("assets"):
        parts.append('<p style="color:#6b7280;">（本次无素材）</p>')
    parts.append("</div></section>")

    parts.append('<script src="./workshop.js"></script>')
    parts.append("</body></html>")

    index = out / "index.html"
    index.write_text("\n".join(parts), encoding="utf-8")
    (out / "workshop.css").write_text(WORKSHOP_CSS, encoding="utf-8")
    (out / "workshop.js").write_text(WORKSHOP_JS, encoding="utf-8")

    return {"title": title, "index": str(index),
            "css": str(out / "workshop.css"), "js": str(out / "workshop.js"),
            "copy_count": len(data.get("copy", [])), "asset_count": len(data.get("assets", []))}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="build_workshop.py", description="生成纯离线 HTML 素材工坊")
    parser.add_argument("--input", required=True)
    parser.add_argument("--out-dir", required=True, dest="out_dir")
    args = parser.parse_args(argv)

    try:
        result = build(args.input, args.out_dir)
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 生成工坊失败: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())