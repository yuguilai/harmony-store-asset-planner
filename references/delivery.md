# 交付包（上架信息.md + images/）

最终交付给开发者的是**一个文档 + 一个图片文件夹**。文件夹数量与结构以开发者要求为准。

## 默认形态（最简）

```text
交付包/
├── 上架信息.md
├── images/
│   ├── 详情图-01.png
│   ├── 详情图-02.png
│   ├── 应用图标-216.png
│   ├── 应用图标-1024.png
│   └── ...
└── 文案.docx        可选
```

## 多设备形态（开发者需要时）

加 `--by-device`：

```text
交付包/
├── 上架信息.md
├── images/
│   ├── 手机/
│   ├── 平板/
│   ├── PC/
│   └── 手表/
└── 文案.docx
```

## 组装命令

```bash
python3 scripts/deliver.py --manifest deliver.json --out-dir 交付包 --docx
# 多设备
python3 scripts/deliver.py --manifest deliver.json --out-dir 交付包 --by-device --docx
```

## deliver.json

```json
{
  "listing": {
    "app_name": "碳迹", "version": "1.0.0", "version_type": "formal", "language": "zh",
    "fields": { "app_name": "碳迹", "short_description": "说一句，碳有迹。",
                "app_description": "...", "keywords": ["低碳", "环保", "碳足迹"],
                "category": "工具 / 效率", "tags": ["低碳", "环保"] },
    "sources": { "tags": "待核实：以 AGC 后台标签库为准" }
  },
  "assets": [
    {"path": "/abs/详情图-01.png", "filename": "详情图-01.png",
     "label": "一句话记好碳账", "device": "phone", "kind": "screenshot", "spec": "1080×1920"}
  ]
}
```

`listing` 原样传给 `build_listing_doc`；`assets` 决定图片拷贝与文档里的素材清单。

## 上架信息.md 内容

由 `build_listing_doc.py` 生成，包含：

1. 版本类型 / 版本号 / 语言 / 日期
2. 核心信息（可直接复制）
3. 测试版本专用字段（仅测试版）
4. 可选信息（开发者提供才列）
5. 素材清单
6. 待核实项
7. 说明

## 约束

- `images/` 里只放通过校验的素材；不合格或未提供的不放。
- 文案必须通过 `check_copy` 字数校验。
- 正式版文档不出现「测试说明 / 新版本特性」。
- 标签库、尺寸查不到时标「待核实」，不编造。