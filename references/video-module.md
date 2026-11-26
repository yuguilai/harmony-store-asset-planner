# 功能八：宣传视频（独立可选模块）

## 触发条件

**只有用户在范围确认时选了「仅视频」，或主动提出视频需求时才进入。默认不生成，不进主流程。**

## 技术路线：代码即画面（确定性渲染）

- 页面暴露一个按时间点渲染的函数：输入任意时间点就画出那一帧，**结果永远相同**。
- **禁止任何不确定性来源**：
  - 不用当前时间、不用 `Date.now()`；
  - 随机数必须带种子（内置 `mulberry32` 确定性随机）；
  - 不依赖上一帧遗留状态（每帧独立渲染）。
- 必须等字体和图片都加载完成后再渲染，避免字体闪变或空白帧。
- 实现位于 `assets/video-engine/frame-engine.js`。

## 动画质量

- 丰富的动画效果，包括**弹簧动画**。
- 弹簧用**闭式公式**直接计算（二阶系统单位阶跃响应的解析解），**不使用过渡或计时器**。
- 目标值多次变化时，把每次变化的弹簧响应**叠加**：`value(t) = v0 + Σ (vᵢ − vᵢ₋₁)·step(t − tᵢ)`，保证任意时间点画面唯一确定、可复现。
- 已验证：同一时间点两次渲染（中间插入其它帧）结果一致。

## 输出参数

- 分辨率 **720p**（横屏 1280×720 / 竖屏 720×1280，按需）。
- 时长 **15–30 秒**；帧率 **24fps**。
- 预置两种风格模板：`ui-flash`（界面快闪）、`feature-narrative`（功能叙事）。

> 该范围是**主动收窄**的，目的是控制沙箱内存（约 1GB）与渲染时间风险，稳定性优先于规格。

## 实现方式与沙箱适配

需求原定「无头浏览器逐帧截图 + ffmpeg 合成」。**本沙箱实测：无 ffmpeg、无任何视频编码库，且 headless chromium 不含 H.264 编码器**（但支持 VP8/VP9/AV1）。因此落地路线为：

- 逐帧渲染 → WebCodecs（chromium 内）**VP9** 编码 → 自研纯 JS muxer 封装。
- **输出语义（避免误导）**：有 ffmpeg 时主输出 **H.264 MP4**（AGC 可直传）+ WebM；无 ffmpeg 时主输出 **WebM**，并明确提示需转 H.264，**不把 VP9 命名为 `.mp4`**。如确需 VP9-in-MP4，用 `--vp9-mp4` 显式生成 `-vp9.mp4`。
- 同时可选导出 **PNG 帧序列**作为保底。
- 启动时通过 `browser_util.py` **自动探测已安装的 chromium**（含 Windows `%LOCALAPPDATA%`、系统 Chrome/Edge），兼容目录版本不匹配。
- **设计决策**：无 ffmpeg 时输出 WebM 而非伪装 MP4，避免产出无法通过 AGC 校验的假 MP4；安装 ffmpeg 后自动输出 H.264 MP4。
- 生成端时长限制为 **15–30 秒**（主动收窄以控制内存与渲染时间）；规格表中视频时长 15–120 秒是 AGC 校验口径，二者不冲突：生成端更保守，校验端按规格。

## 调用

```bash
python3 scripts/render_video.py --name 宣传片 --workspace out \
  --orientation landscape --duration 15 --style ui-flash \
  --title "随手记账" --subtitle "每一笔都清清楚楚" \
  --images screenshot1.png --frames-out
```

参数：`--orientation landscape|portrait`、`--duration`、`--fps`、`--style`、`--title`、`--subtitle`、`--features`、`--images`、`--bitrate`、`--frames-out`。

## 版本迭代

与其它产物一致：`宣传片-1.mp4`、`宣传片-2.mp4`，旧版保留。

## 相关文件

- `assets/video-engine/frame-engine.js` — 确定性帧渲染内核
- `assets/video-engine/muxers.js` — MP4(VP9) / WebM 纯 JS 封装
- `assets/video-engine/video-runner.html` — 渲染页（暴露 `window.__renderVideo`）
- `scripts/render_video.py` — 渲染调度