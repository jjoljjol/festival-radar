/* 축제레이더 — data/snapshot.json을 읽어 목록을 그린다. */
(function () {
  "use strict";

  var SNAPSHOT_URL = "data/snapshot.json";
  var state = {
    snapshot: null,
    day: "all",
    region: "all",
    indoorOnly: false,
    sortByDistance: false,
    userLoc: null
  };

  function $(id) { return document.getElementById(id); }

  function fmtDate(yyyymmdd) {
    if (!yyyymmdd || yyyymmdd.length !== 8) return yyyymmdd || "";
    return yyyymmdd.slice(4, 6) + "." + yyyymmdd.slice(6, 8);
  }
  function fmtKst(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d)) return iso;
    return d.toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  }
  function haversineKm(lat1, lon1, lat2, lon2) {
    var R = 6371, dLat = (lat2 - lat1) * Math.PI / 180, dLon = (lon2 - lon1) * Math.PI / 180;
    var a = Math.sin(dLat / 2) * Math.sin(dLat / 2)
      + Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180)
      * Math.sin(dLon / 2) * Math.sin(dLon / 2);
    return 2 * R * Math.asin(Math.sqrt(a));
  }
  var MATCH_LABEL = { near: "근처 관광지 예측", sigungu: "시군구 평균 예측", none: "예측 없음" };
  function matchLabel(level) { return MATCH_LABEL[level] || level || "예측 없음"; }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function overlapsDay(f, dayKey) {
    var d = state.snapshot.weekend[dayKey];
    return f.startDate <= d.replace(/-/g, "") && d.replace(/-/g, "") <= f.endDate;
  }

  function filtered() {
    var list = state.snapshot.festivals.slice();
    if (state.day !== "all") list = list.filter(function (f) { return overlapsDay(f, state.day); });
    if (state.region !== "all") list = list.filter(function (f) { return f.region === state.region; });
    if (state.indoorOnly) list = list.filter(function (f) { return f.indoor; });
    if (state.sortByDistance && state.userLoc) {
      list.forEach(function (f) {
        f._dist = haversineKm(state.userLoc.lat, state.userLoc.lon, f.lat, f.lon);
      });
      list.sort(function (a, b) { return a._dist - b._dist; });
    } else {
      list.sort(function (a, b) { return b.score - a.score; });
    }
    return list;
  }

  function renderSummary() {
    var s = state.snapshot;
    var sat = s.weekend.sat.slice(5).replace("-", "."), sun = s.weekend.sun.slice(5).replace("-", ".");
    var drop = s.dropped || {};
    // 예보 전(강수확률 없음)은 목록에 남기되 "추천" 카운트와 분리해서 병기한다.
    var pending = s.pending || 0;
    var recommended = Math.max(0, (s.passed || 0) - pending);
    $("summary").innerHTML =
      '<div class="big">' + esc(sat) + "–" + esc(sun) + " 주말 · 축제 " + s.total + "곳 중 " + recommended + "곳 추천"
      + (pending ? " · 예보 전 " + pending + "곳" : "") + "</div>"
      + '<div class="drop">제외: 강수 70% 이상 ' + (drop.rain || 0) + "곳 · 혼잡 1.5배 이상 " + (drop.crowd || 0) + "곳"
      + (drop.other ? " · 기타 " + drop.other + "곳" : "")
      + "</div>"
      + '<div class="drop">기준일 ' + esc(s.baseDate) + " · 스냅샷 " + esc(fmtKst(s.generatedAt)) + " (KST)</div>";
    $("footMeta").textContent = "AIorSI · 축제레이더 · 데이터 기준 " + s.baseDate
      + " · 스냅샷 " + fmtKst(s.generatedAt) + " (KST)" + (s.isSample ? " · 샘플 데이터" : "");
  }

  function renderRegions() {
    var sel = $("regionSel");
    var regions = [];
    state.snapshot.festivals.forEach(function (f) {
      if (f.region && regions.indexOf(f.region) === -1) regions.push(f.region);
    });
    regions.sort();
    sel.innerHTML = '<option value="all">전국</option>' + regions.map(function (r) {
      return '<option value="' + esc(r) + '">' + esc(r) + "</option>";
    }).join("");
    sel.value = state.region;
  }

  function renderCards() {
    var list = filtered();
    var box = $("cards");
    box.innerHTML = "";
    $("emptyMsg").hidden = list.length !== 0;
    list.forEach(function (f) {
      var el = document.createElement("article");
      el.className = "card";
      el.tabIndex = 0;
      var dist = (state.sortByDistance && state.userLoc && f._dist != null)
        ? '<span>거리 <b>' + f._dist.toFixed(1) + "km</b></span>" : "";
      // 강수확률이 없으면 예보 전(0점)이다 — derive.py 의 판정과 같은 기준.
      var pending = !(f.weather && f.weather.pop != null);
      el.innerHTML =
        "<h2>" + esc(f.title)
        + (f.indoor ? '<span class="badge indoor">실내 · 비 와도 됨</span>' : "")
        + (pending ? '<span class="badge pending">예보 전</span>' : "") + "</h2>"
        + '<div class="meta">' + esc(fmtDate(f.startDate)) + "–" + esc(fmtDate(f.endDate)) + " · " + esc(f.region || f.addr) + "</div>"
        + '<div class="stats">'
        + "<span>강수 <b>" + (pending ? "예보 전" : esc(f.weather.pop + "%")) + "</b></span>"
        + "<span>혼잡 <b>" + esc(f.congestion && f.congestion.multiplier != null ? "×" + f.congestion.multiplier : "—") + "</b></span>"
        + "<span>점수 <b>" + (pending ? "—" : esc(f.score)) + "</b></span>"
        + dist
        + "</div>"
        + '<div class="score-note">' + (pending
          ? "기상청 단기예보 범위 밖이라 점수를 매기지 않았습니다 (예보 전)."
          : "점수는 AIorSI 자체 산출 · 집중률은 한국관광공사 예측") + "</div>";
      el.addEventListener("click", function () { openDetail(f); });
      el.addEventListener("keydown", function (e) { if (e.key === "Enter") openDetail(f); });
      box.appendChild(el);
    });
  }

  function openDetail(f) {
    var s = state.snapshot;
    var nearby = s.festivals.filter(function (g) {
      return g.id !== f.id && haversineKm(f.lat, f.lon, g.lat, g.lon) <= 5;
    }).sort(function (a, b) {
      return haversineKm(f.lat, f.lon, a.lat, a.lon) - haversineKm(f.lat, f.lon, b.lat, b.lon);
    });
    var nearbyHtml = nearby.length ? '<div class="nearby"><b>근처 다른 축제 (5km 이내)</b><ul>'
      + nearby.map(function (g) {
        return "<li>" + esc(g.title) + " — " + haversineKm(f.lat, f.lon, g.lat, g.lon).toFixed(1) + "km · 점수 " + esc(g.score) + "</li>";
      }).join("") + "</ul></div>" : "";
    $("detailBody").innerHTML =
      '<button class="close" type="button" id="dlgClose">닫기</button>'
      + "<h2>" + esc(f.title) + (f.indoor ? '<span class="badge indoor">실내 · 비 와도 됨</span>' : "")
      + (f.weather && f.weather.pop == null ? '<span class="badge pending">예보 전</span>' : "") + "</h2>"
      + (f.image ? '<img src="' + esc(f.image) + '" alt="" loading="lazy" referrerpolicy="no-referrer">' : "")
      + "<dl>"
      + "<dt>기간</dt><dd>" + esc(fmtDate(f.startDate)) + " – " + esc(fmtDate(f.endDate)) + "</dd>"
      + "<dt>장소</dt><dd>" + esc(f.place || f.addr || "") + "</dd>"
      + "<dt>주소</dt><dd>" + esc(f.addr || "") + "</dd>"
      + "<dt>이용요금</dt><dd>" + esc(f.fee || "정보 없음") + "</dd>"
      + "<dt>강수확률</dt><dd>" + (f.weather && f.weather.pop != null
        ? esc("주말 최대 " + f.weather.pop + "%") : "예보 전 (기상청 단기예보 범위 밖)") + "</dd>"
      + "<dt>혼잡도</dt><dd>" + esc(f.congestion && f.congestion.multiplier != null
        ? "예측 " + f.congestion.multiplier + "배 (" + matchLabel(f.congestion.matchLevel) + ")" : "예측 없음") + " · 한국관광공사 예측</dd>"
      + "<dt>점수</dt><dd>" + (f.weather && f.weather.pop == null
        ? esc(f.scoreNote || "예보 전") : esc(f.score) + " — " + esc(f.scoreNote || "")) + "</dd>"
      + (f.homepage ? "<dt>공식 안내</dt><dd><a href=\"" + esc(f.homepage) + '" target="_blank" rel="noopener">공식 홈페이지</a></dd>' : "")
      + (f.tel ? "<dt>문의</dt><dd>" + esc(f.tel) + "</dd>" : "")
      + "<dt>정보 기준일</dt><dd>" + esc(s.baseDate) + "</dd>"
      + "</dl>"
      + nearbyHtml;
    var img = $("detailBody").querySelector("img");
    if (img) img.addEventListener("error", function () { img.remove(); });
    var dlg = $("detailDlg");
    if (typeof dlg.showModal === "function") dlg.showModal();
    $("dlgClose").addEventListener("click", function () { dlg.close(); });
  }

  function applyTheme() {
    var saved = null;
    try { saved = localStorage.getItem("fr-theme"); } catch (e) { /* 무시 */ }
    var theme = saved || (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    document.documentElement.setAttribute("data-theme", theme);
  }

  function bind() {
    $("daySel").addEventListener("change", function (e) { state.day = e.target.value; renderCards(); });
    $("regionSel").addEventListener("change", function (e) { state.region = e.target.value; renderCards(); });
    $("indoorBtn").addEventListener("click", function (e) {
      state.indoorOnly = !state.indoorOnly;
      e.currentTarget.setAttribute("aria-pressed", String(state.indoorOnly));
      renderCards();
    });
    $("distBtn").addEventListener("click", function (e) {
      var btn = e.currentTarget;
      if (!navigator.geolocation) { alert("이 브라우저는 위치 기능을 지원하지 않습니다."); return; }
      btn.textContent = "위치 확인 중…";
      navigator.geolocation.getCurrentPosition(function (pos) {
        state.userLoc = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        state.sortByDistance = true;
        btn.setAttribute("aria-pressed", "true");
        btn.textContent = "내 위치 기준 거리순 ✓";
        renderCards();
      }, function () {
        btn.textContent = "내 위치 기준 거리순";
        alert("위치 접근이 거부됐습니다. 거리순 정렬을 쓸 수 없습니다.");
      }, { timeout: 8000 });
    });
    $("themeBtn").addEventListener("click", function () {
      var cur = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", cur);
      try { localStorage.setItem("fr-theme", cur); } catch (e) { /* 무시 */ }
    });
    window.addEventListener("offline", function () { $("offlineBanner").hidden = false; });
    window.addEventListener("online", function () { $("offlineBanner").hidden = true; });
    if (!navigator.onLine) $("offlineBanner").hidden = false;
  }

  function init() {
    applyTheme();
    bind();
    fetch(SNAPSHOT_URL, { cache: "no-cache" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (snap) {
        state.snapshot = snap;
        $("sampleBanner").hidden = !snap.isSample;
        renderSummary();
        renderRegions();
        $("filters").hidden = false;
        renderCards();
      })
      .catch(function (err) {
        $("summary").innerHTML = '<div class="big">데이터를 불러오지 못했습니다.</div>'
          + '<div class="drop">네트워크를 확인한 뒤 새로고침해 주세요. (' + esc(err.message) + ")</div>";
      });
    if ("serviceWorker" in navigator) {
      window.addEventListener("load", function () {
        navigator.serviceWorker.register("sw.js").catch(function () { /* 오프라인 기능 없이 계속 */ });
      });
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
