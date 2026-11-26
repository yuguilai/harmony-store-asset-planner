# 功能六：HTML 素材工坊

生成一个**纯离线** HTML 页面，把文案和素材预览内嵌进去。用户可在浏览器里直接复制文案、查看图片、把素材下载到本地，再从本地文件夹拖到 AGC 上传页。

## 定位

工坊是"查看 + 复制 + 下载"的便利层。它**不做跨页面的文件拖拽**（浏览器安全限制下不可行），也不发起任何网络请求。

## 离线保证

- 不引入任何外部资源：无 CDN、无外链、无网络请求。
- 素材以 data URI 内嵌，页面自包含。
- 脚本外置为同目录独立文件 `workshop.js`（相对引用，非网络请求）。
- 满足纯离线市场的上架要求。

## 调用

```bash
python3 scripts/build_workshop.py --input workshop.json --out-dir workshop_out
```

`workshop.json`：

```json
{
  "title": "记账应用 上架素材工坊",
  "copy": [
    {"kind": "short_description", "locale": "zh", "text": "鸿蒙高效记账",
     "note": "对应功能：记一笔快速记账"}
  ],
  "assets": [
    {"label": "手机-横向截图-1", "path": "/abs/a.png", "filename": "手机-横向截图-1.png"}
  ]
}
```

## 产物

- `index.html`：文案区（每条含复制按钮与审核自查备注）+ 素材区（预览 + 下载按钮）
- `workshop.css`、`workshop.js`：外置样式与脚本

## 使用说明（给用户）

1. 用浏览器打开 `index.html`（双击即可，无需服务器）。
2. 点「复制」把文案粘贴到 AGC 填写框。
3. 点「下载」把素材存到本地文件夹。
4. 回到 AGC 上传页，从本地文件夹拖入对应素材。