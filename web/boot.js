// 每一頁最先跑的（一般 script，不是 module）：補瀏覽器缺的功能，再決定載入哪一份程式。
// 1. 其他裝置是用 http://192.168… 開的，瀏覽器不當它是安全的網址，crypto.randomUUID 與 crypto.subtle 不給用，每一種瀏覽器都要補。
// 2. 舊的 iPad（iOS 16.4 以前）看不懂部分寫法，改載 /old/ 那一份（build/make_old.py 轉的）。
// 這個檔案自己要用舊瀏覽器看得懂的寫法。
(function () {
  function add(where, name, value) { if (where && !where[name]) Object.defineProperty(where, name, { value: value, configurable: true, writable: true }); }
  var list = [Array.prototype, Object.getPrototypeOf(Int8Array.prototype)];
  function at(n) { n = Math.trunc(n) || 0; return this[n < 0 ? this.length + n : n]; }
  function lastIndex(fn, self) { for (var i = this.length - 1; i >= 0; i--) if (fn.call(self, this[i], i, this)) return i; return -1; }
  list.forEach(function (p) {
    add(p, 'at', at);
    add(p, 'findLastIndex', lastIndex);
    add(p, 'findLast', function (fn, self) { return this[lastIndex.call(this, fn, self)]; });
  });
  add(String.prototype, 'at', at);
  add(Object, 'hasOwn', function (o, k) { return Object.prototype.hasOwnProperty.call(o, k); });
  add(Object, 'groupBy', function (all, fn) { var out = Object.create(null), i = 0; for (var x of all) { var k = fn(x, i++); (out[k] = out[k] || []).push(x); } return out; });
  add(Map, 'groupBy', function (all, fn) { var out = new Map(), i = 0; for (var x of all) { var k = fn(x, i++); if (!out.has(k)) out.set(k, []); out.get(k).push(x); } return out; });
  add(Promise, 'withResolvers', function () { var o = {}; o.promise = new Promise(function (a, b) { o.resolve = a; o.reject = b; }); return o; });
  add(window, 'structuredClone', function (v) {
    var seen = new Map();
    return (function copy(x) {
      if (x === null || typeof x !== 'object' || x instanceof Blob) return x;
      if (seen.has(x)) return seen.get(x);
      if (x instanceof Date) return new Date(+x);
      if (x instanceof ArrayBuffer) return x.slice(0);
      if (ArrayBuffer.isView(x)) return x.slice ? x.slice() : new DataView(x.buffer.slice(0), x.byteOffset, x.byteLength);
      var out = Array.isArray(x) ? [] : x instanceof Map ? new Map() : x instanceof Set ? new Set() : {};
      seen.set(x, out);
      if (x instanceof Map) x.forEach(function (b, a) { out.set(copy(a), copy(b)); });
      else if (x instanceof Set) x.forEach(function (a) { out.add(copy(a)); });
      else Object.keys(x).forEach(function (k) { out[k] = copy(x[k]); });
      return out;
    })(v);
  });
  add(crypto, 'randomUUID', function () {
    var b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = b[6] & 15 | 64;
    b[8] = b[8] & 63 | 128;
    return Array.from(b, function (x, i) { return (i === 4 || i === 6 || i === 8 || i === 10 ? '-' : '') + (x + 256).toString(16).slice(1); }).join('');
  });
  // iPadOS 16.4 以前全螢幕只有加 webkit 前綴的名字。兩種都有的瀏覽器不能動，不然 fullscreenchange 會來兩次
  var asks = Element.prototype;
  if (!document.exitFullscreen && document.webkitExitFullscreen && asks.webkitRequestFullscreen) {
    Object.defineProperty(document, 'fullscreenElement', { get: function () { return document.webkitFullscreenElement || null; }, configurable: true });
    Object.defineProperty(document, 'fullscreenEnabled', { get: function () { return !!document.webkitFullscreenEnabled; }, configurable: true });
    add(document, 'exitFullscreen', function () { document.webkitExitFullscreen(); return Promise.resolve(); });
    add(asks, 'requestFullscreen', function () { this.webkitRequestFullscreen(); return Promise.resolve(); });
    document.addEventListener('webkitfullscreenchange', function () { document.dispatchEvent(new Event('fullscreenchange')); });
  }
  // 解開 EPUB（zip 的 deflate，RFC 1951）。iOS 16.4 以前沒有內建。書裡的檔案都不大，收齊了一次解。
  var EXTRA = [0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0], FAR = [0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13];
  function starts(extra, from) { var out = [], n = from; extra.forEach(function (e) { out.push(n); n += 1 << e; }); return out; }
  var LEN = starts(EXTRA, 3), DIST = starts(FAR, 1);
  LEN[28] = 258;
  /** 每個符號的碼長 → 查表：低 15 位元（反過來的碼）→ 符號 << 4 | 碼長 */
  function table(sizes) {
    var max = Math.max.apply(null, sizes) || 1, out = new Uint16Array(1 << max), code = 0;
    for (var bits = 1; bits <= max; bits++, code <<= 1) for (var sym = 0; sym < sizes.length; sym++) if (sizes[sym] === bits) {
      for (var r = 0, k = 0; k < bits; k++) if (code & 1 << k) r |= 1 << bits - 1 - k;
      for (; r < 1 << max; r += 1 << bits) out[r] = sym << 4 | bits;
      code++;
    }
    return { max: max, map: out };
  }
  window.grInflate = function (src) {
    var out = new Uint8Array(Math.max(1024, src.length * 4)), n = 0, at = 0, hold = 0, have = 0, last = false, fixed = null;
    function need(k) { if (at > src.length + 4) throw new Error('壓縮的內容不完整'); while (have < k) { hold |= (src[at++] || 0) << have; have += 8; } }
    function take(k) { if (!k) return 0; need(k); var v = hold & (1 << k) - 1; hold >>>= k; have -= k; return v; }
    function sym(t) { need(t.max); var v = t.map[hold & (1 << t.max) - 1], k = v & 15; if (!k) throw new Error('壓縮的內容壞了'); hold >>>= k; have -= k; return v >> 4; }
    function room(k) { if (n + k <= out.length) return; var more = new Uint8Array(Math.max(out.length * 2, n + k)); more.set(out); out = more; }
    while (!last) {
      last = !!take(1);
      var kind = take(2), a, b;
      if (kind === 0) {
        hold >>>= have & 7; have -= have & 7;
        var size = take(8) | take(8) << 8;
        take(8); take(8);
        at -= have >> 3; hold = have = 0; // 多讀進來的還回去
        room(size);
        out.set(src.subarray(at, at + size), n);
        n += size; at += size;
        continue;
      }
      if (kind === 3) throw new Error('壓縮的內容壞了');
      if (kind === 1) {
        if (!fixed) { var f = []; for (var i = 0; i < 288; i++) f.push(i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8); fixed = [table(f), table(new Array(30).fill(5))]; }
        a = fixed[0]; b = fixed[1];
      } else {
        var lits = take(5) + 257, dists = take(5) + 1, codes = take(4) + 4, sizes = new Array(19).fill(0), all = [];
        [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15].slice(0, codes).forEach(function (x) { sizes[x] = take(3); });
        var t = table(sizes);
        while (all.length < lits + dists) {
          var s = sym(t), again = s === 16 ? 3 + take(2) : s === 17 ? 3 + take(3) : s === 18 ? 11 + take(7) : 1, v = s === 16 ? all[all.length - 1] : s > 16 ? 0 : s;
          while (again--) all.push(v);
        }
        a = table(all.slice(0, lits)); b = table(all.slice(lits));
      }
      for (;;) {
        var c = sym(a);
        if (c < 256) { if (n === out.length) room(1); out[n++] = c; continue; }
        if (c === 256) break;
        var len = LEN[c - 257] + take(EXTRA[c - 257]), d = sym(b), back = DIST[d] + take(FAR[d]);
        if (back > n) throw new Error('壓縮的內容壞了');
        room(len);
        for (var q = 0; q < len; q++, n++) out[n] = out[n - back];
      }
    }
    return out.slice(0, n);
  };
  add(window, 'DecompressionStream', function (format) {
    if (format !== 'deflate-raw') throw new TypeError('只會解 deflate-raw');
    var parts = [];
    return new TransformStream({
      transform: function (x) { parts.push(new Uint8Array(x)); },
      flush: function (to) {
        var size = parts.reduce(function (sum, x) { return sum + x.length; }, 0), all = new Uint8Array(size), k = 0;
        parts.forEach(function (x) { all.set(x, k); k += x.length; });
        to.enqueue(grInflate(all));
      },
    });
  });
  // 書裡加密過的字型要 SHA-1 才解得開（EPUB 規定的，不是拿來保密）
  window.grDigest = function (kind, data) {
    if (crypto.subtle) return crypto.subtle.digest(kind, data);
    var m = data instanceof ArrayBuffer ? new Uint8Array(data) : new Uint8Array(data.buffer, data.byteOffset, data.byteLength), n = m.length;
    var all = new Uint8Array(((n + 8 >> 6) + 1) * 64), v = new DataView(all.buffer), h = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0], w = new Uint32Array(80);
    all.set(m);
    all[n] = 128;
    v.setUint32(all.length - 8, Math.floor(n / 536870912));
    v.setUint32(all.length - 4, n << 3);
    function turn(x, k) { return x << k | x >>> 32 - k; }
    for (var o = 0; o < all.length; o += 64) {
      for (var i = 0; i < 80; i++) w[i] = i < 16 ? v.getUint32(o + i * 4) : turn(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
      var a = h[0], b = h[1], c = h[2], d = h[3], e = h[4];
      for (i = 0; i < 80; i++) {
        var f = i < 20 ? [b & c | ~b & d, 0x5a827999] : i < 40 ? [b ^ c ^ d, 0x6ed9eba1] : i < 60 ? [b & c | b & d | c & d, 0x8f1bbcdc] : [b ^ c ^ d, 0xca62c1d6];
        var t = turn(a, 5) + f[0] + e + f[1] + w[i] | 0;
        e = d; d = c; c = turn(b, 30); b = a; a = t;
      }
      h = [h[0] + a | 0, h[1] + b | 0, h[2] + c | 0, h[3] + d | 0, h[4] + e | 0];
    }
    var out = new DataView(new ArrayBuffer(20));
    h.forEach(function (x, i) { out.setInt32(i * 4, x); });
    return Promise.resolve(out.buffer);
  };

  var old = false;
  try { new RegExp('(?<!a)b'); new Function('class A { static { this.b = 1; } }'); } catch (e) { old = true; }
  window.grOld = old;
  function tr(text) { var g = window.grText; return g && g.words[text] || text; } // 這裡還沒有 ui/text.js
  var s = document.createElement('script');
  s.type = 'module';
  s.src = (old ? '/old' : '') + document.currentScript.dataset.main;
  s.onerror = function () { var p = document.createElement('p'); p.textContent = old ? tr('這台裝置的瀏覽器太舊，打不開。更新系統後再試。') : tr('頁面沒有載入完整，請重新整理。'); p.style.cssText = 'padding:24px;font:16px sans-serif'; document.body.append(p); };
  document.head.append(s);
})();
