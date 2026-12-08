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
