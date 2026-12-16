// moneyplan-blog — 최소 스크립트 (모바일 메뉴, 현재 연도 표시)
(function () {
  "use strict";

  var toggle = document.querySelector(".nav-toggle");
  var nav = document.getElementById("site-nav");

  if (toggle instanceof HTMLButtonElement && nav) {
    toggle.addEventListener("click", function () {
      var open = nav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });

    nav.addEventListener("click", function (event) {
      if (event.target instanceof HTMLAnchorElement) {
        nav.classList.remove("is-open");
        toggle.setAttribute("aria-expanded", "false");
      }
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && nav.classList.contains("is-open")) {
        nav.classList.remove("is-open");
        toggle.setAttribute("aria-expanded", "false");
        toggle.focus();
      }
    });
  }

  // 같은 사이트 내부 링크만 남기고, 외부 링크는 새 창에서 열기
  var host = window.location.hostname;
  document.querySelectorAll(".prose a[href^='http']").forEach(function (link) {
    try {
      var url = new URL(link.href);
      if (url.hostname !== host) {
        link.setAttribute("target", "_blank");
        link.setAttribute("rel", "noopener noreferrer");
      }
    } catch (e) {
      /* 잘못된 URL은 무시 */
    }
  });
})();

// 글 검색 (제목·태그·요약 인덱스)
(function () {
  "use strict";
  var toggle = document.querySelector(".search-toggle");
  var panel = document.getElementById("search-panel");
  var input = document.getElementById("search-input");
  var box = document.getElementById("search-results");
  if (!toggle || !panel || !input || !box) return;
  var index = null, loading = false;
  function norm(s) { return String(s || "").toLowerCase().replace(/[\s\-_/·,.]/g, ""); }
  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function load() {
    if (index || loading) return;
    loading = true;
    fetch("/search-index.json").then(function (r) { return r.json(); })
      .then(function (data) { index = data; render(); })
      .catch(function () { box.innerHTML = '<p class="search-empty">검색 목록을 불러오지 못했습니다.</p>'; });
  }
  function render() {
    var q = norm(input.value);
    if (!q) { box.innerHTML = ""; return; }
    if (!index) { box.innerHTML = '<p class="search-empty">불러오는 중…</p>'; return; }
    var tokens = input.value.trim().toLowerCase().split(/\s+/).map(norm).filter(Boolean);
    var hits = index.filter(function (p) {
      var hay = norm(p.title + " " + (p.tags || []).join(" ") + " " + p.desc + " " + p.summary);
      return tokens.every(function (t) { return hay.indexOf(t) !== -1; });
    }).slice(0, 10);
    if (!hits.length) {
      box.innerHTML = '<p class="search-empty">"' + esc(input.value.trim()) + '" 검색 결과가 없습니다.</p>';
      return;
    }
    box.innerHTML = hits.map(function (p) {
      return '<a class="search-result" role="option" href="' + esc(p.url) + '">' +
        '<span class="search-result-title">' + esc(p.title) + "</span>" +
        '<span class="search-result-meta">' + esc(p.date) +
        ((p.tags && p.tags.length) ? " · " + esc(p.tags.slice(0, 3).join(" · ")) : "") +
        "</span></a>";
    }).join("");
  }
  toggle.addEventListener("click", function () {
    var open = panel.hidden;
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) { load(); input.focus(); }
  });
  input.addEventListener("input", render);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !panel.hidden) {
      panel.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
      toggle.focus();
    }
  });
})();
