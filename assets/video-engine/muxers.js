// muxers.js — 纯 JS 容器封装（无外部依赖，纯离线）
//
// 提供：
//   MP4Muxer  —— 把 VP9 编码帧封装为 MP4（ISO-BMFF，VP9 sample entry + vpcC）
//   WebMMuxer —— 把 VP9 编码帧封装为 WebM（EBML/Matroska）
//
// 都只处理单条视频轨，输入为 WebCodecs EncodedVideoChunk 的原始字节。

(function (global) {
  'use strict';

  function bytes(str) {
    var a = new Uint8Array(str.length);
    for (var i = 0; i < str.length; i++) a[i] = str.charCodeAt(i);
    return a;
  }
  function concat(arrays) {
    var len = 0;
    for (var i = 0; i < arrays.length; i++) len += arrays[i].length;
    var out = new Uint8Array(len);
    var off = 0;
    for (var j = 0; j < arrays.length; j++) { out.set(arrays[j], off); off += arrays[j].length; }
    return out;
  }
  function num(n, size) {
    var a = new Uint8Array(size);
    for (var i = size - 1; i >= 0; i--) { a[i] = n & 0xff; n = Math.floor(n / 256); }
    return a;
  }
  function box(type, payload) {
    var p = concat(payload);
    var out = new Uint8Array(8 + p.length);
    out.set(num(8 + p.length, 4), 0);
    out.set(bytes(type), 4);
    out.set(p, 8);
    return out;
  }
  function fullbox(type, version, flags, payload) {
    return box(type, [new Uint8Array([version, (flags >> 16) & 255, (flags >> 8) & 255, flags & 255])].concat(payload));
  }

  // --------------------------- MP4 ---------------------------

  function ftypBox() {
    return box('ftyp', [bytes('isom'), num(0x200, 4), bytes('isom'), bytes('iso2'), bytes('mp41')]);
  }
  function mvhd(timescale, duration) {
    return fullbox('mvhd', 0, 0, [
      num(0, 4), num(0, 4), num(timescale, 4), num(duration, 4),
      num(0x00010000, 4), num(0x0100, 2), num(0, 2), num(0, 4), num(0, 4),
      num(0x00010000, 4), num(0, 4), num(0, 4), num(0, 4), num(0x00010000, 4),
      num(0, 4), num(0, 4), num(0, 4), num(0x40000000, 4),
      num(0, 4), num(0, 4), num(0, 4), num(0, 4), num(0, 4), num(0, 4),
      num(2, 4)
    ]);
  }
  function tkhd(duration, width, height) {
    return fullbox('tkhd', 0, 0x000007, [
      num(0, 4), num(0, 4), num(1, 4), num(0, 4), num(duration, 4),
      num(0, 4), num(0, 4),
      num(0, 2), num(0, 2), num(0, 2), num(0, 2),
      num(0x00010000, 4), num(0, 4), num(0, 4), num(0, 4), num(0x00010000, 4),
      num(0, 4), num(0, 4), num(0, 4), num(0x40000000, 4),
      num(Math.round(width * 65536), 4), num(Math.round(height * 65536), 4)
    ]);
  }
  function mdhd(timescale, duration) {
    return fullbox('mdhd', 0, 0, [num(0, 4), num(0, 4), num(timescale, 4), num(duration, 4), num(0x55C4, 2), num(0, 2)]);
  }
  function hdlr() {
    return fullbox('hdlr', 0, 0, [num(0, 4), bytes('vide'), num(0, 4), num(0, 4), num(0, 4), bytes('VideoHandler\u0000')]);
  }
  function vmhd() { return fullbox('vmhd', 0, 1, [num(0, 2), num(0, 2), num(0, 2), num(0, 2)]); }
  function dinf() { return box('dinf', [fullbox('dref', 0, 0, [num(1, 4), fullbox('url ', 0, 1, [])])]); }
  function vpcC() {
    return fullbox('vpcC', 1, 0, [num(0, 1), num(0, 1), num(0x82, 1), num(1, 1), num(1, 1), num(1, 1), num(0, 2)]);
  }
  function vp09Entry(width, height) {
    var compressorname = new Uint8Array(32);
    var body = concat([
      num(0, 6), num(1, 2),
      num(0, 2), num(0, 2), num(0, 4), num(0, 4), num(0, 4),
      num(width, 2), num(height, 2),
      num(0x00480000, 4), num(0x00480000, 4),
      num(0, 4), num(1, 2), compressorname,
      num(0x0018, 2), num(0xFFFF, 2),
      vpcC()
    ]);
    return box('vp09', [body]);
  }
  function stsd(width, height) { return fullbox('stsd', 0, 0, [num(1, 4), vp09Entry(width, height)]); }
  function stts(count, delta) { return fullbox('stts', 0, 0, [num(1, 4), num(count, 4), num(delta, 4)]); }
  function stsc() { return fullbox('stsc', 0, 0, [num(1, 4), num(1, 4), num(1, 4), num(1, 4)]); }
  function stsz(sizes) {
    var out = [num(0, 4), num(sizes.length, 4)];
    for (var i = 0; i < sizes.length; i++) out.push(num(sizes[i], 4));
    return fullbox('stsz', 0, 0, out);
  }
  function stco(offsets) {
    var out = [num(offsets.length, 4)];
    for (var i = 0; i < offsets.length; i++) out.push(num(offsets[i], 4));
    return fullbox('stco', 0, 0, out);
  }

  function MP4Muxer(opts) {
    this.width = opts.width;
    this.height = opts.height;
    this.fps = opts.fps;
    this.samples = [];
  }
  MP4Muxer.prototype.addFrame = function (data) { this.samples.push(data); };
  MP4Muxer.prototype.finalize = function () {
    var fps = this.fps, frames = this.samples.length;
    if (!frames) throw new Error('MP4Muxer: 没有帧');
    var ftyp = ftypBox();
    var mdatPayload = concat(this.samples);
    var mdat = box('mdat', [mdatPayload]);
    var dataStart = ftyp.length + 8;
    var offsets = [], cum = 0;
    for (var i = 0; i < frames; i++) { offsets.push(dataStart + cum); cum += this.samples[i].length; }
    var movieTimescale = 1000;
    var movieDuration = Math.round(frames / fps * movieTimescale);
    var moov = box('moov', [
      mvhd(movieTimescale, movieDuration),
      box('trak', [
        tkhd(movieDuration, this.width, this.height),
        box('mdia', [
          mdhd(fps, frames),
          hdlr(),
          box('minf', [
            vmhd(), dinf(),
            box('stbl', [stsd(this.width, this.height), stts(frames, 1), stsc(), stsz(this.samples.map(function (s) { return s.length; })), stco(offsets)])
          ])
        ])
      ])
    ]);
    return concat([ftyp, mdat, moov]);
  };

  // --------------------------- WebM ---------------------------

  function idBytes(id) {
    if (id > 0xFFFFFF) return new Uint8Array([(id >>> 24) & 255, (id >>> 16) & 255, (id >>> 8) & 255, id & 255]);
    if (id > 0xFFFF) return new Uint8Array([(id >>> 16) & 255, (id >>> 8) & 255, id & 255]);
    if (id > 0xFF) return new Uint8Array([(id >>> 8) & 255, id & 255]);
    return new Uint8Array([id & 255]);
  }
  function encodeVarSize(value) {
    var len = 1;
    while (value >= Math.pow(2, 7 * len) - 1) len++;
    var out = new Uint8Array(len);
    var v = value;
    for (var i = len - 1; i >= 0; i--) { out[i] = v & 0xff; v = Math.floor(v / 256); }
    out[0] |= (1 << (8 - len));
    return out;
  }
  function uintBytes(n, minBytes) {
    var arr = [];
    var v = n;
    do { arr.unshift(v & 0xff); v = Math.floor(v / 256); } while (v > 0);
    while (arr.length < (minBytes || 1)) arr.unshift(0);
    return new Uint8Array(arr);
  }
  function el(id, payload) { return concat([idBytes(id), encodeVarSize(payload.length), payload]); }
  function elUint(id, n) { return el(id, uintBytes(n)); }
  function elStr(id, s) { return el(id, bytes(s)); }
  function elFloat(id, f) {
    var b = new Uint8Array(8);
    new DataView(b.buffer).setFloat64(0, f);
    return el(id, b);
  }

  function ebmlHeader() {
    return el(0x1A45DFA3, concat([
      elUint(0x4286, 1), elUint(0x42F7, 1), elUint(0x42F2, 4), elUint(0x42F3, 8),
      elStr(0x4282, 'webm'), elUint(0x4287, 2), elUint(0x4285, 2)
    ]));
  }

  function WebMMuxer(opts) {
    this.width = opts.width;
    this.height = opts.height;
    this.fps = opts.fps;
    this.frames = []; // {data, key, timeMs}
  }
  WebMMuxer.prototype.addFrame = function (data, isKey, timeMs) {
    this.frames.push({ data: data, key: !!isKey, timeMs: timeMs });
  };
  WebMMuxer.prototype.finalize = function () {
    var fps = this.fps, frames = this.frames.length;
    if (!frames) throw new Error('WebMMuxer: 没有帧');
    var durationMs = Math.round(frames / fps * 1000);

    var info = el(0x1549A966, concat([
      elUint(0x2AD7B1, 1000000),
      elFloat(0x4489, durationMs),
      elStr(0x4D80, 'harmony-store-asset-planner'),
      elStr(0x5741, 'harmony-store-asset-planner')
    ]));

    var video = el(0xE0, concat([elUint(0xB0, this.width), elUint(0xBA, this.height)]));
    var track = el(0xAE, concat([
      elUint(0xD7, 1),
      elUint(0x73C5, 1),
      elUint(0x83, 1),
      elUint(0x9C, 0),
      elStr(0x86, 'V_VP9'),
      elStr(0x22B59C, 'und'),
      elUint(0x23E383, Math.round(1000000000 / fps)),
      video
    ]));
    var tracks = el(0x1654AE6B, track);

    var blocks = [elUint(0xE7, 0)];
    for (var i = 0; i < frames; i++) {
      var f = this.frames[i];
      var rel = Math.max(0, Math.round(f.timeMs));
      var header = concat([uintBytes(1), new Uint8Array([(rel >> 8) & 0xff, rel & 0xff, f.key ? 0x80 : 0x00])]);
      blocks.push(el(0xA3, concat([header, f.data])));
    }
    var cluster = el(0x1F43B675, concat(blocks));

    var segmentPayload = concat([info, tracks, cluster]);
    var segment = el(0x18538067, segmentPayload);

    return concat([ebmlHeader(), segment]);
  };

  global.VideoMuxers = { MP4Muxer: MP4Muxer, WebMMuxer: WebMMuxer };
})(typeof window !== 'undefined' ? window : this);