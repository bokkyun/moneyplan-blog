// moneyplan-blog — 내 종목 차트분석기 검색바
// /static/krx_stocks.json ([코드, 종목명, 시장]) 을 받아 종목명·초성·6자리 코드로 검색하고
// 고르면 https://moneycalai.com/chart-tool?code=<6자리코드> 를 새 탭으로 연다.
(function () {
  "use strict";

  var CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ";
  var CHO_SET = {};
  for (var c = 0; c < CHO.length; c++) CHO_SET[CHO.charAt(c)] = true;

  var stocksPromise = null;

  function loadStocks(endpoint) {
    if (!stocksPromise) {
      stocksPromise = fetch(endpoint, { credentials: "same-origin" })
        .then(function (res) {
          if (!res.ok) throw new Error("http " + res.status);
          return res.json();
        })
        .then(function (data) {
          if (!Array.isArray(data)) throw new Error("bad list");
          return data;
        })
        .catch(function (err) {
          stocksPromise = null; // 다음 입력 때 다시 시도
          throw err;
        });
    }
    return stocksPromise;
  }

  function norm(text) {
    return String(text || "").toLowerCase().replace(/[\s\-_/·,.()&%+]/g, "");
  }

  // 한글 음절을 초성으로 바꾼다. 한글이 아닌 글자(영문·숫자)는 소문자 그대로 둔다.
  function toChosung(text) {
    var out = "";
    var s = String(text || "");
    for (var i = 0; i < s.length; i++) {
      var code = s.charCodeAt(i);
      if (code >= 0xac00 && code <= 0xd7a3) {
        out += CHO.charAt(Math.floor((code - 0xac00) / 588));
      } else {
        var ch = s.charAt(i).toLowerCase();
        if (ch.trim() && !CHO_SET[ch]) out += ch;
      }
    }
    return out;
  }

  function isChosungQuery(q) {
    var s = q.replace(/\s+/g, "");
    if (!s) return false;
    for (var i = 0; i < s.length; i++) {
      if (!CHO_SET[s.charAt(i)]) return false;
    }
    return true;
  }

  function esc(text) {
    return String(text == null ? "" : text).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function search(list, rawQuery, limit) {
    var raw = String(rawQuery || "").trim();
    if (!raw) return [];
    var q = norm(raw);
    var digits = /^\d+$/.test(raw);
    var choQuery = digits ? "" : (isChosungQuery(raw) ? raw.replace(/\s+/g, "") : "");
    var lower = raw.toLowerCase();
    var hits = [];

    for (var i = 0; i < list.length; i++) {
      var item = list[i];
      var code = String(item[0] || "");
      var name = String(item[1] || "");
      var market = String(item[2] || "");
      var nameNorm = norm(name);
      var score = -1;

      if (digits) {
        if (code === raw) score = 100;
        else if (code.indexOf(raw) === 0) score = 85;
        else if (code.indexOf(raw) > 0) score = 50;
      } else {
        if (code === raw) score = 100;
        else if (name === raw) score = 96;
        else if (nameNorm === q) score = 94;
        else if (name.toLowerCase().indexOf(lower) === 0) score = 88;
        else if (nameNorm.indexOf(q) === 0) score = 84;
        else if (name.toLowerCase().indexOf(lower) > 0) score = 72;
        else if (nameNorm.indexOf(q) > 0) score = 68;
        else if (choQuery) {
          var cho = toChosung(name);
          if (cho === choQuery) score = 80;
          else if (cho.indexOf(choQuery) === 0) score = 62;
          else if (cho.indexOf(choQuery) > 0) score = 45;
        }
      }

      if (score >= 0) {
        // 짧고 검색어와 앞부분이 맞는 이름을 우선한다.
        hits.push({ code: code, name: name, market: market, score: score, len: name.length, idx: i });
      }
    }

    hits.sort(function (a, b) {
      return (b.score - a.score) || (a.len - b.len) || (a.idx - b.idx);
    });
    return hits.slice(0, limit || 8);
  }

  function initWidget(root) {
    var endpoint = root.getAttribute("data-endpoint") || "/static/krx_stocks.json";
    var toolUrl = root.getAttribute("data-tool-url") || "https://moneycalai.com/chart-tool";
    var input = root.querySelector(".stock-search-input");
    var list = root.querySelector(".stock-search-list");
    var form = root.querySelector(".stock-search-form");
    if (!input || !list || !form) return;

    var listId = list.id || "stock-search-list";
    var stocks = null;
    var loading = false;
    var loadFailed = false;
    var hits = [];
    var active = -1;

    function toolHref(code) {
      return toolUrl + "?code=" + encodeURIComponent(code);
    }

    function openCode(code) {
      var href = toolHref(code);
      var win = window.open(href, "_blank", "noopener");
      if (win) win.opener = null;
      close();
    }

    function close() {
      list.hidden = true;
      list.innerHTML = "";
      hits = [];
      active = -1;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    }

    function setActive(next) {
      var options = list.querySelectorAll(".stock-result");
      if (!options.length) return;
      if (active >= 0 && active < options.length) {
        options[active].classList.remove("is-active");
        options[active].setAttribute("aria-selected", "false");
      }
      active = ((next % options.length) + options.length) % options.length;
      options[active].classList.add("is-active");
      options[active].setAttribute("aria-selected", "true");
      input.setAttribute("aria-activedescendant", options[active].id);
      if (options[active].scrollIntoView) options[active].scrollIntoView({ block: "nearest" });
    }

    function renderMessage(text) {
      list.innerHTML = '<li class="stock-search-empty" role="presentation">' + esc(text) + "</li>";
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      hits = [];
      active = -1;
      input.removeAttribute("aria-activedescendant");
    }

    function render() {
      var q = input.value.trim();
      if (!q) { close(); return; }
      if (loading) { renderMessage("종목 목록을 불러오는 중…"); return; }
      if (loadFailed || !stocks) {
        renderMessage("종목 목록을 불러오지 못했습니다. 6자리 코드를 직접 입력해 Enter를 누르면 열립니다.");
        return;
      }
      hits = search(stocks, q, 8);
      if (!hits.length) {
        var msg = /^\d{6}$/.test(q)
          ? q + " 코드를 찾지 못했습니다. 그래도 Enter를 누르면 차트분석기에서 열립니다."
          : '"' + q + '" 검색 결과가 없습니다. 종목명이나 6자리 코드를 확인해 주세요.';
        renderMessage(msg);
        return;
      }
      list.innerHTML = hits.map(function (item, i) {
        return '<li role="presentation"><a class="stock-result" role="option" id="' + esc(listId) + '-opt-' + i +
          '" href="' + esc(toolHref(item.code)) + '" target="_blank" rel="noopener" aria-selected="false" data-code="' +
          esc(item.code) + '" tabindex="-1"><span class="stock-result-name">' + esc(item.name) +
          '</span><span class="stock-result-meta"><span class="stock-result-code">' + esc(item.code) +
          '</span><span class="stock-result-market">' + esc(item.market) + "</span></span></a></li>";
      }).join("");
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      active = -1;
      input.removeAttribute("aria-activedescendant");
    }

    function ensureStocks() {
      if (stocks || loading) return;
      loading = true;
      loadFailed = false;
      loadStocks(endpoint).then(function (data) {
        stocks = data;
        loading = false;
        if (root.contains(document.activeElement) || input.value.trim()) render();
      }).catch(function () {
        loading = false;
        loadFailed = true;
        if (input.value.trim()) render();
      });
    }

    input.addEventListener("focus", ensureStocks);
    input.addEventListener("input", function () { ensureStocks(); render(); });

    input.addEventListener("keydown", function (event) {
      if (event.key === "ArrowDown") {
        if (!list.hidden && hits.length) { event.preventDefault(); setActive(active + 1); }
      } else if (event.key === "ArrowUp") {
        if (!list.hidden && hits.length) { event.preventDefault(); setActive(active - 1); }
      } else if (event.key === "Escape") {
        if (!list.hidden) { close(); }
      }
    });

    // 결과 클릭: 앵커의 새 탭 링크를 그대로 따라간다(키보드 선택 시에는 openCode).
    list.addEventListener("mousedown", function (event) {
      // blur 로 목록이 먼저 닫히지 않게 막는다.
      event.preventDefault();
    });
    list.addEventListener("click", function (event) {
      var option = event.target instanceof Element ? event.target.closest(".stock-result") : null;
      if (!option) return;
      var code = option.getAttribute("data-code");
      if (code) {
        event.preventDefault();
        openCode(code);
      }
    });

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var q = input.value.trim();
      if (active >= 0 && hits[active]) {
        openCode(hits[active].code);
        return;
      }
      if (hits.length) {
        openCode(hits[0].code);
        return;
      }
      if (/^\d{6}$/.test(q)) {
        openCode(q);
        return;
      }
      ensureStocks();
      render();
    });

    input.addEventListener("blur", function () {
      window.setTimeout(function () {
        if (!root.contains(document.activeElement)) close();
      }, 120);
    });

    document.addEventListener("click", function (event) {
      if (!root.contains(event.target)) close();
    });
  }

  document.querySelectorAll("[data-stock-search]").forEach(initWidget);
})();
