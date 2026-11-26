# 功能九：宣传海报（独立可选）

海报由 **AI 根据应用画像与主视觉设计版面**（SVG/HTML 设计稿），脚本只负责渲染与校验。海报是独立入口，不套固定模板。

## 尺寸

需求未定义海报尺寸，默认提供三种开箱尺寸，并支持自定义宽高：

| 预设 | 尺寸 |
|---|---|
| portrait（竖版） | 1080×1920 |
| square（方版） | 1080×1080 |
| landscape（横版） | 1920×1080 |

## 调用

```bash
# AI 设计稿 → 渲染（推荐）
python3 scripts/render_design.py --design 海报.svg --device phone --asset-id portrait \
  --name 宣传海报 --workspace out

# 快速草稿（固定版式，仅用于试版）
python3 scripts/compose_poster.py --inputs a.png --preset portrait --name 草稿 --workspace out
```

预设尺寸参考（设计画布用）：portrait 1080×1920 / square 1080×1080 / landscape 1920×1080。

## 版面

- 构图、主图位置、标题层级、装饰由 AI 设计（不同活动/版本可不同）。
- 保持品牌一致：主色取自 logo/应用，文字对比度足够，安全区左右 6%、底部 6%。
- 中文字体缺失时硬失败（不产出乱码），可用 `--font`。

## 版本迭代

与展示图一致：按「名称-版本号」命名，旧版保留供对比，可指定最终版：

```bash
python3 scripts/versioning.py --workspace out --name 宣传海报 --action list
python3 scripts/versioning.py --workspace out --name 宣传海报 --action set-final --version 2
```

## 输出

同时输出 SVG（矢量）与 PNG（位图）。