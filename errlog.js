/* errlog.js：匿名記錄造訪者遇到的問題，送到 GoatCounter「事件」（路徑以 err/ 開頭）。
   不記錄個人資料、不使用 Cookie；每次開頁最多送 8 筆，同一問題只送一次。
   紀錄格式：err/<類型> | <頁面> | <細節>；三個網站共用同一份檔案，改了要三站同步。
   類型：js＝程式錯誤、promise＝非同步錯誤、res＝檔案載入失敗、media＝影音無法播放、
         rage＝短時間連點同一處（可能按了沒反應）、slow＝頁面載入很慢、其他＝網站自訂（window.errlog）。 */
(function () {
  if (window.errlog) return;
  var sent = {}, queue = [], total = 0, MAX = 8, timer = null, tries = 0;
  var page = location.pathname.replace(/index\.html$/, "");

  function clip(s, k) {
    s = String(s == null ? "" : s).replace(/\s+/g, " ").replace(/\d{5,}/g, "N").trim();
    return s.length > k ? s.slice(0, k) + "…" : s;
  }
  function file(u) {
    if (!u) return "";
    try {
      var x = new URL(u, location.href);
      return (x.origin === location.origin ? "" : x.host) + x.pathname;
    } catch (e) { return clip(u, 80); }
  }
  function env() {
    var ua = navigator.userAgent, os = /iPhone|iPad|iPod/.test(ua) ? "iOS" : /Android/.test(ua) ? "Android" :
      /Windows/.test(ua) ? "Windows" : /Mac OS/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "其他";
    var br = /Line\//.test(ua) ? "LINE" : /FBAN|FBAV/.test(ua) ? "Facebook" : /Edg\//.test(ua) ? "Edge" :
      /SamsungBrowser/.test(ua) ? "Samsung" : /CriOS|Chrome\//.test(ua) ? "Chrome" : /FxiOS|Firefox\//.test(ua) ? "Firefox" :
      /Safari\//.test(ua) ? "Safari" : "其他";
    return os + " " + br;
  }
  function flush() {
    var gc = window.goatcounter;
    if (gc && gc.count) {
      while (queue.length) { try { gc.count(queue.shift()); } catch (e) { break; } }
    }
    if (!queue.length || ++tries > 30) { clearInterval(timer); timer = null; queue = queue.length ? [] : queue; }
  }
  function log(type, detail) {
    var key = type + "|" + detail;
    if (sent[key] || total >= MAX) return;
    sent[key] = 1; total++;
    queue.push({ path: clip("err/" + type + " | " + page + " | " + detail, 300), title: env(), event: true });
    if (!timer) { tries = 0; timer = setInterval(flush, 1000); }
    flush();
  }
  window.errlog = function (type, detail) {
    try { log(clip(type || "app", 20), clip(detail, 160)); } catch (e) {}
  };

  /* 程式錯誤與檔案載入失敗（capture 才收得到圖片、音檔等元素的錯誤） */
  window.addEventListener("error", function (e) {
    try {
      var t = e.target;
      if (t && t !== window && t.tagName) {
        var tag = t.tagName.toLowerCase(), url = t.currentSrc || t.src || t.href || "";
        if (/gc\.zgo\.at/.test(url)) return; /* 統計程式被擋，本來就送不出去 */
        if ((tag === "audio" || tag === "video") && t.error) {
          window.errlog("media", tag + " 代碼" + t.error.code + " " + file(url));
        } else {
          window.errlog("res", tag + " " + file(url));
        }
        return;
      }
      var msg = e.message || (e.error && e.error.message) || "";
      if (!e.filename && /^Script error\.?$/.test(msg)) return; /* 外部網站程式的錯誤，看不到內容 */
      window.errlog("js", clip(msg, 110) + " @ " + file(e.filename) + ":" + (e.lineno || 0));
    } catch (x) {}
  }, true);

  window.addEventListener("unhandledrejection", function (e) {
    try {
      var r = e.reason;
      window.errlog("promise", clip(r && (r.message || r.name) || r, 140));
    } catch (x) {}
  });

  /* 2 秒內連點同一處 5 次以上（可能按了沒反應）；加減鈕、輸入框不算 */
  var lastEl = null, clicks = [];
  document.addEventListener("click", function (e) {
    try {
      var el = e.target && e.target.closest ? e.target.closest("a,button,label,summary,[role=button],[onclick]") || e.target : e.target;
      if (!el || !el.tagName || /^(INPUT|SELECT|TEXTAREA|OPTION)$/.test(el.tagName) || el.closest("[data-norage]")) return;
      var txt = clip(el.getAttribute("aria-label") || el.textContent || "", 24);
      /* ＋／－、箭頭這類本來就會連按的鈕：看畫面上的字，不看 aria-label（加減鈕的 aria-label 是長句，2026-12 曾誤報） */
      if ((el.textContent || "").replace(/\s/g, "").length <= 1) return;
      var now = Date.now();
      if (el !== lastEl) { lastEl = el; clicks = []; }
      clicks.push(now);
      clicks = clicks.filter(function (x) { return now - x < 2000; });
      if (clicks.length === 5) {
        var name = el.tagName.toLowerCase() + (el.id ? "#" + el.id : el.className && typeof el.className === "string" ? "." + el.className.split(/\s+/)[0] : "");
        window.errlog("rage", name + " 「" + txt + "」");
      }
    } catch (x) {}
  }, true);

  /* 頁面載入超過 8 秒 */
  window.addEventListener("load", function () {
    setTimeout(function () {
      try {
        var n = performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
        var ms = n ? n.loadEventStart : 0;
        if (ms > 8000) window.errlog("slow", ms > 20000 ? "載入超過 20 秒" : "載入 8–20 秒");
      } catch (x) {}
    }, 0);
  });
})();
