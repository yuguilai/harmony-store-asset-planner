// frame-engine.js — 确定性帧渲染内核（代码即画面）
//
// 设计约束（来自需求）：
//  1. 页面暴露一个按时间点渲染的函数：输入任意时间点画出那一帧，结果永远相同。
//  2. 不使用任何不确定性来源：不用当前时间、不用未播种随机数、不依赖上一帧状态。
//  3. 弹簧动画用闭式公式直接计算，不使用过渡/计时器。
//  4. 目标值多次变化时，把每次变化的弹簧响应叠加，保证任意时间点画面唯一确定、可复现。
//
// 用法：
//   const ctx = canvas.getContext('2d');
//   FrameEngine.renderFrame(ctx, tMs, config);
//   const v = FrameEngine.springValue(tMs, keyframes, {omega, zeta});

(function (global) {
  'use strict';

  var DEFAULT_SPRING = { omega: 6.0, zeta: 0.55 };

  // 单位阶跃响应（二阶欠阻尼系统），闭式解。
  function springStepResponse(t, omega, zeta) {
    if (t <= 0) return 0;
    if (zeta < 1) {
      var wd = omega * Math.sqrt(1 - zeta * zeta);
      var env = Math.exp(-zeta * omega * t);
      return 1 - env * (Math.cos(wd * t) + (zeta * omega / wd) * Math.sin(wd * t));
    }
    // 临界/过阻尼退化形式（确定性）
    return 1 - Math.exp(-omega * t) * (1 + omega * t);
  }

  // 关键帧数组叠加：keyframes = [{t: ms, value: v}, ...]，按 t 升序，第一项为初始值。
  // 位置(t) = value0 + Σ (value_i - value_{i-1}) * step(t - t_i)
  function springValue(tMs, keyframes, params) {
    params = params || DEFAULT_SPRING;
    var base = keyframes[0].value;
    var total = base;
    var prev = base;
    for (var i = 1; i < keyframes.length; i++) {
      var kf = keyframes[i];
      var delta = kf.value - prev;
      if (tMs >= kf.t) {
        total += delta * springStepResponse((tMs - kf.t) / 1000, params.omega, params.zeta);
      }
      prev = kf.value;
    }
    return total;
  }

  function easeOutCubic(x) {
    x = Math.min(1, Math.max(0, x));
    return 1 - Math.pow(1 - x, 3);
  }

  // 带种子的确定性随机数（替代 Math.random）
  function mulberry32(seed) {
    var s = seed >>> 0;
    return function () {
      s = (s + 0x6D2B79F5) | 0;
      var t = Math.imul(s ^ (s >>> 15), 1 | s);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function roundedRect(ctx, x, y, w, h, r) {
    r = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function drawCentered(ctx, text, cx, y, size, color, weight) {
    ctx.save();
    ctx.font = (weight || 600) + ' ' + size + 'px "Noto Sans CJK SC","WenQuanYi Micro Hei",sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = color;
    ctx.fillText(text, cx, y);
    ctx.restore();
  }

  var STYLES = ['ui-flash', 'feature-narrative'];

  function renderFrame(ctx, tMs, cfg) {
    var W = cfg.width, H = cfg.height;
    var dur = cfg.durationMs;
    var style = cfg.style || 'ui-flash';
    var bgTop = cfg.bgTop || '#1c2f57', bgBottom = cfg.bgBottom || '#0a1327';
    var accent = cfg.accent || '#4c8dff';
    var text = cfg.title || '';
    var sub = cfg.subtitle || '';
    var images = cfg.images || [];

    // 背景（确定性渐变）
    var g = ctx.createLinearGradient(0, 0, 0, H);
    g.addColorStop(0, bgTop);
    g.addColorStop(1, bgBottom);
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);

    // 确定性装饰粒子
    var rnd = mulberry32(cfg.seed || 7);
    ctx.save();
    ctx.globalAlpha = 0.25;
    for (var p = 0; p < 26; p++) {
      var px = rnd() * W;
      var py = rnd() * H;
      var pr = 2 + rnd() * 5;
      var drift = (tMs / 1000) * (8 + rnd() * 20);
      ctx.fillStyle = accent;
      ctx.beginPath();
      ctx.arc(px, (py + drift) % H, pr, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    if (style === 'feature-narrative') {
      renderNarrative(ctx, tMs, cfg, W, H, accent);
    } else {
      renderFlash(ctx, tMs, cfg, W, H, accent, images);
    }

    if (text) {
      var spring = cfg.spring || DEFAULT_SPRING;
      var ky = H * 0.82;
      var y = springValue(tMs, [
        { t: 0, value: ky + 90 },
        { t: Math.round(dur * 0.12), value: ky }
      ], spring);
      var alpha = Math.min(1, tMs / Math.max(1, dur * 0.12));
      ctx.save();
      ctx.globalAlpha = alpha;
      drawCentered(ctx, text, W / 2, y, Math.round(H * 0.075), '#ffffff', 700);
      ctx.restore();
    }
    if (sub) {
      var sAlpha = Math.min(1, Math.max(0, (tMs - dur * 0.25) / (dur * 0.2)));
      ctx.save();
      ctx.globalAlpha = sAlpha;
      drawCentered(ctx, sub, W / 2, H * 0.90, Math.round(H * 0.036), '#d7e2f5', 400);
      ctx.restore();
    }
  }

  function renderFlash(ctx, tMs, cfg, W, H, accent, images) {
    var dur = cfg.durationMs;
    var n = images.length || 3;
    var segMs = dur / n;
    var idx = Math.min(n - 1, Math.floor(tMs / segMs));
    var localT = tMs - idx * segMs;

    var img = images[idx] || null;
    var cardW = W * 0.46, cardH = H * 0.56;
    var spring = { omega: 9.0, zeta: 0.62 };
    // 进入该段时：从 0.82 弹到 1.0（弹簧闭式叠加，确定性）
    var pop = springValue(localT, [
      { t: 0, value: 0.82 },
      { t: 0, value: 1.0 }
    ], spring);
    var cx = W / 2, cy = H * 0.42;
    var cw = cardW * (0.9 + 0.1 * pop), ch = cardH * (0.9 + 0.1 * pop);

    // 卡片
    ctx.save();
    ctx.shadowColor = 'rgba(0,0,0,0.45)';
    ctx.shadowBlur = 40;
    ctx.shadowOffsetY = 18;
    ctx.fillStyle = 'rgba(255,255,255,0.06)';
    roundedRect(ctx, cx - cw / 2, cy - ch / 2, cw, ch, 28);
    ctx.fill();
    ctx.restore();

    // 图像或占位
    if (img) {
      var ia = img.width / img.height;
      var dw = cw * 0.86, dh = dw / ia;
      if (dh > ch * 0.9) { dh = ch * 0.9; dw = dh * ia; }
      ctx.save();
      roundedRect(ctx, cx - dw / 2, cy - dh / 2, dw, dh, 18);
      ctx.clip();
      ctx.drawImage(img, cx - dw / 2, cy - dh / 2, dw, dh);
      ctx.restore();
    } else {
      ctx.save();
      ctx.strokeStyle = accent;
      ctx.lineWidth = 3;
      roundedRect(ctx, cx - cw / 2 + 24, cy - ch / 2 + 24, cw - 48, ch * 0.5, 14);
      ctx.stroke();
      for (var li = 0; li < 4; li++) {
        var ly = cy - ch / 2 + 24 + ch * 0.2 + li * 26;
        ctx.fillStyle = 'rgba(255,255,255,0.35)';
        roundedRect(ctx, cx - cw / 2 + 40, ly, (cw - 96) * (0.5 + 0.12 * li), 10, 5);
        ctx.fill();
      }
      ctx.restore();
    }
  }

  function renderNarrative(ctx, tMs, cfg, W, H, accent) {
    var dur = cfg.durationMs;
    var spring = cfg.spring || DEFAULT_SPRING;
    var features = cfg.features || ['快速记账', '自动报表', '多端同步'];
    var startY = H * 0.30;
    for (var i = 0; i < features.length; i++) {
      var kt = Math.round(dur * (0.22 + i * 0.16));
      var x = springValue(tMs, [
        { t: 0, value: -W * 0.6 },
        { t: kt, value: W * 0.08 }
      ], spring);
      var alpha = Math.min(1, Math.max(0, (tMs - kt) / (dur * 0.12) + 1));
      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, alpha));
      ctx.fillStyle = 'rgba(255,255,255,0.10)';
      roundedRect(ctx, x, startY + i * (H * 0.17), W * 0.84, H * 0.12, 20);
      ctx.fill();
      ctx.fillStyle = accent;
      roundedRect(ctx, x + 18, startY + i * (H * 0.17) + H * 0.035, 14, H * 0.05, 7);
      ctx.fill();
      drawCentered(ctx, features[i], x + W * 0.42, startY + i * (H * 0.17) + H * 0.06,
        Math.round(H * 0.05), '#ffffff', 600);
      ctx.restore();
    }
  }

  global.FrameEngine = {
    renderFrame: renderFrame,
    springValue: springValue,
    springStepResponse: springStepResponse,
    easeOutCubic: easeOutCubic,
    mulberry32: mulberry32,
    STYLES: STYLES,
    DEFAULT_SPRING: DEFAULT_SPRING
  };
})(typeof window !== 'undefined' ? window : this);