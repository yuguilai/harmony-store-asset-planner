# 功能五：素材生成（AI 设计 → 渲染 → 自检）

## 设计原则（重要）

**画面由 AI 根据应用内容设计，脚本不套固定模板。** 每张详情图对应一个 SVG/HTML 设计稿：

- **一图一截图**：开发者提供几张截图，就生成几张详情图；每张讲一个卖点。
- **画布按截图方向**：竖图 → 9:16（手机 1080×1920）；横图 → 16:9（手机 1920×1080）；平板 2:3（1280×1920）/ 3:2（1920×1280）。
- **标题、副标题、标签、构图由 Agent 设计**：先看截图内容提炼卖点，再决定版式；不同页面不要共用同一模板。
- 配色、装饰、文案位置由 AI 决定，但须与品牌一致（取应用主色/logo 色）。
- 文案放在安全区内（左右 6%、底部 6%），与截图保持留白。
- 设计稿自带背景（详情图应不透明）；图标类可为透明背景。

## 渲染与校验（脚本负责）

```bash
python3 scripts/render_design.py --design 01-小迹.svg --device phone --asset-id portrait \
  --name 01-小迹 --workspace out
python3 scripts/render_design.py --batch designs.json
```

脚本保证：
- **设计稿画布比例校验**：SVG 的 viewBox / width×height、HTML 的 `data-canvas="WxH"` 必须与目标一致（容差 1%），否则 exit 2，避免"半空图"被判合格；
- 按规格渲染；比例 / 最小边 / 体积 / 疑似空白 / 透明背景 / debug 告警校验；
- **无 chromium 时 SVG 自动降级**为纯 Python 渲染（结果标 `engine=fallback` 并告警）；
- **SVG 设计稿同时输出矢量源**（`.svg`）；HTML 设计稿保留 `.html` 源；
- 先校验后落盘；版本不覆盖；
- **批量渲染复用同一浏览器会话并串行执行**（1GB 沙箱禁止并发）。

## 快速草稿（非主路径）

`compose_showcase.py` 可用固定策略（single/row/stack/grid/collage）快速出草稿或拼贴，但**不应作为最终交付**；最终图应来自 AI 设计稿。

```bash
python3 scripts/compose_showcase.py --inputs a.png,b.png --device phone --asset-id portrait --name 草稿 --workspace out
```

## 图标生成

- 设计稿由**模型基于应用画像产出 SVG**，脚本负责规格化与位图导出。
- 导出两个规格位图：**216×216 与 1024×1024**。
- **手表端图标必须透明背景**：脚本会检查四角区域是否透明，不达标则判定不合格（退出码 2）。
- **先校验后落盘**：图标先渲染到临时目录并自检，只有通过才分配版本号并写入 workspace；失败会清理临时文件、不残留产物、不占用版本号（重做仍是 v1）。
- 若降级渲染遇到不支持的元素，脚本拒绝落盘并返回退出码 1，提示改用基础图元或安装 chromium。

```bash
python3 scripts/gen_icon.py --svg design.svg --name 记账本 --workspace out --device watch
```

模型产出 SVG 时的要求：正方形 viewBox；背景留白（手表端需透明）；配色与构图体现应用核心特征。

## 编号命名与版本迭代

- 每件产物按「页面名 + 版本号」命名，如 `主页-1`、`主页-2`。
- 用户要求修改时生成 `主页-2`，并**保留 `主页-1` 供对比，不得覆盖**。
- 可指定某一版为最终版：

```bash
python3 scripts/versioning.py --workspace out --name 主页 --action list
python3 scripts/versioning.py --workspace out --name 主页 --action set-final --version 2
```

## 逐件自检

每件产物生成后立刻检查：

- 尺寸是否匹配目标设备
- 格式是否在允许列表
- 文件大小是否超限
- **是否近乎空白**：仅当「有效内容 <2% 且颜色 ≤3 种」判失败；极简设计（纯色底 + 居中标记）只告警不误杀
- **debug/测试文案**：检查 PNG 元数据与文件名中的 debug/test/draft/测试/调试/水印，命中给告警
- **截图内容是否完整**（列表 / 图表 / 设置项是否被底部导航栏遮挡、是否停在页面中部）——这是语义问题，脚本只能校验规格，需人工核对；不完整时建议重新截取滚动到底部的页面
- 图标是否正方形
- 手表图标是否透明
- 同设备截图与视频方向是否一致

```bash
python3 scripts/asset_check.py --file <path> --device <d> --asset-id <id>
```

不合格的**单独标出并局部重生成**，不影响其他已合格的产物。

## 边界处理

- 用户只提供了部分设备的截图：问清是否需要为其他设备制作；没有对应截图或不需要则跳过该设备，不阻塞整个流程。
- 用户没有任何截图：展示图无法生成，**明确告知并建议先补截图**（不要伪造截图内容）。
- 中文字体：图片内文字需中文字体；脚本会按 **Windows（msyh/simhei/simsun）/ macOS（PingFang/Hiragino）/ Linux（Noto CJK/文泉驿）** 顺序自动探测，**全缺失时对含中文的标题硬失败**（不产出乱码），可用 `--font` 指定（见 `references/offline-and-market.md`）。