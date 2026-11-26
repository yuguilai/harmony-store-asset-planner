# 双市场适配、离线保证与降级策略

## 双市场目标

本 Skill 需能上架到 **小红书 Skill 市场**（纯离线）与 **华为云码道** 两个环境。

- **小红书市场（纯离线）**：禁止任何外部网络请求，不依赖用户配置的外部模型。**核心链路必须完全本地化。**
- **码道环境（可联网）**：可在本地轨道基础上，把"用户自行配置 AI 生图或视频模型"作为**可选增强分支**。

## 联网增强位（仅声明，不默认启用）

- 架构上保留增强位与**用途声明**；本地合成路径**始终是默认与保底**。
- 本次不接入任何具体第三方模型。
- 若未来启用联网增强，必须：
  1. 明确声明联网用途与目标；
  2. 保证本地路径仍可独立完成核心任务（降级保底）。

## 本地降级矩阵

凡是需要联网或特定能力的地方，均有本地降级：

| 能力 | 正常路径 | 缺失时的降级 |
|---|---|---|
| 图像理解（读截图推断功能） | 多模态视觉能力 | **自动探测**；缺失则改为引导用户用文字描述（同构画像） |
| SVG → 位图 | playwright + chromium（自动探测，含 Windows 系统 Chrome/Edge） | `render_design` 与 `svg_render` 都会自动降级为纯 Python SVG 子集渲染（结果标 `engine=fallback` 并告警），支持 rect/circle/line/polygon/path、**linearGradient（rect 完整支持）与 text（中文字体）** |
| 视频编码 | WebCodecs **VP9** + 自研 muxer（本地）；有 ffmpeg 时转 **H.264 MP4** | 无 chromium 时视频不可用；无 ffmpeg 时输出 WebM 并提示转码（不把 VP9 命名为 .mp4） |
| 视频解析（读时长/分辨率） | ffprobe | 内置轻量 ISO-BMFF 解析（`scripts/asset_check.py`） |
| 图片内中文字体 | 系统中文 TTF | **自动探测** Windows/macOS/Linux 常见字体；**含中文文本但无字体时硬失败**（不产出乱码），可用 `--font` 指定 |

## 运行时要求（须显式声明）

| 依赖 | 用途 | 缺失后果 |
|---|---|---|
| Python 3.10+ | 全部脚本 | 不可用 |
| Pillow | 图片读取 / 合成 / 元数据 / 透明检测 | 缺口扫描、展示图、海报、图标位图校验不可用 |
| python-docx | Word 导出 | 仅 Word 输出不可用（可退纯 Markdown） |
| playwright + chromium | SVG 高保真渲染、视频编码 | **SVG 自动降级为 fallback 引擎**；**视频不可用**。启动时自动探测 playwright 目录（含 Windows `%LOCALAPPDATA%`）、系统 Chrome/Edge |
| 中文字体（TTF/TTC） | 图片内中文文字 | 自动探测 Windows/macOS/Linux 常见字体；**全缺失时对含中文的标题硬失败**（不产出乱码），可用 `--font` 指定 |

**纯离线市场注意**：若目标市场不具备 chromium，则图标位图改用 fallback 引擎（Pillow 子集渲染，`scripts/svg_render.py --engine fallback`），视频模块不可用（本沙箱亦无 ffmpeg/H.264）。请据此评估市场运行时。

## 资源约束

- 沙箱内存约 **1GB**、脚本执行有时限。
- 图片合成/视频渲染控制分辨率与时长：
  - 视频限制 **720p、24fps、15–30 秒**；
  - 合成图按目标规格尺寸生成，不无谓放大；
  - 帧序列默认只导出采样帧，避免一次性产出数百张 PNG。
- 纯离线环境下**不得发起网络请求**。

## 环境事实（实测，供排障）

- Python 3.12、Pillow 12、python-docx、playwright(1.62)+chromium 可用。
- **无** ffmpeg / numpy / cv2 / moviepy / cairosvg / imagemagick。
- headless chromium：`VideoEncoder` 可用，支持 VP8/VP9/AV1，**不支持 H.264**。
- 系统含 Noto Sans CJK 中文字体（离线市场不保证，故做探测；缺失时对中文标题硬失败而非乱码）。
- Windows 常见字体（`C:/Windows/Fonts/msyh.ttc`、`simhei.ttf`）与 macOS（`PingFang.ttc`、`Hiragino Sans GB.ttc`）已在候选列表内。
- 若 playwright 期望的浏览器目录与已安装版本不一致，`browser_util.py` 会自动探测并回退到可用的 chromium 可执行文件。