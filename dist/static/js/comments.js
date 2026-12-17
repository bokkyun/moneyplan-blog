/* ==========================================================================
   moneyplan.ai.kr — 글 하단 댓글 (로그인 없이 닉네임 + 비밀번호)
   - 비밀번호는 브라우저에서 PBKDF2-SHA256(댓글 id를 salt로) 해시로 바꿔 전송하며,
     원문은 어디에도 남기지 않는다.
   - 공개 키(publishable/anon)만 사용한다. 목록은 blog_comments_public 뷰에서 읽고,
     삭제는 비밀번호 해시가 일치할 때만 delete_blog_comment RPC가 처리한다.
   ========================================================================== */
(function () {
  "use strict";

  var SB_URL = "https://qrucuqdehrdqgsunfwfd.supabase.co";
  var SB_KEY = "sb_publishable_cCW3GtS5B2ULkTyPjP4niQ_uuRkMyY6";
  var SITE = "moneyplan";
  var LIST_LIMIT = 300;
  var PBKDF2_ITER = 150000;

  var root = document.querySelector("[data-comment-slug]");
  if (!root) return;

  var slug = root.getAttribute("data-comment-slug") || "";
  if (!slug) return;

  var form = root.querySelector("[data-comment-form]");
  var listEl = root.querySelector("[data-comment-list]");
  var emptyEl = root.querySelector("[data-comment-empty]");
  var countEl = root.querySelector("[data-comment-count]");
  var statusEl = root.querySelector("[data-comment-status]");
  var submitBtn = root.querySelector("[data-comment-submit]");
  var loaded = false;

  function setStatus(text, kind) {
    if (!statusEl) return;
    statusEl.textContent = text || "";
    statusEl.className = "comment-status" + (kind ? " is-" + kind : "");
  }

  function api(path, options) {
    var opts = options || {};
    var headers = {
      apikey: SB_KEY,
      "Content-Type": "application/json",
    };
    if (opts.headers) {
      for (var k in opts.headers) {
        if (Object.prototype.hasOwnProperty.call(opts.headers, k)) headers[k] = opts.headers[k];
      }
    }
    return fetch(SB_URL + path, {
      method: opts.method || "GET",
      headers: headers,
      body: opts.body,
      cache: "no-store",
    }).then(function (res) {
      if (!res.ok) {
        return res.text().then(function (t) {
          throw new Error("HTTP " + res.status + " " + (t || "").slice(0, 200));
        });
      }
      var ct = res.headers.get("content-type") || "";
      if (ct.indexOf("json") === -1) return null;
      return res.json();
    });
  }

  function toHex(buf) {
    var bytes = new Uint8Array(buf);
    var hex = "";
    for (var i = 0; i < bytes.length; i += 1) {
      hex += ("0" + bytes[i].toString(16)).slice(-2);
    }
    return hex;
  }

  function uuid() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    var b = new Uint8Array(16);
    window.crypto.getRandomValues(b);
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    var h = [];
    for (var i = 0; i < 16; i += 1) h.push(("0" + b[i].toString(16)).slice(-2));
    return (
      h.slice(0, 4).join("") + "-" + h.slice(4, 6).join("") + "-" +
      h.slice(6, 8).join("") + "-" + h.slice(8, 10).join("") + "-" +
      h.slice(10, 16).join("")
    );
  }

  /* 비밀번호 → PBKDF2-SHA256 해시. salt는 댓글 id라서 댓글마다 다르고,
     같은 비밀번호라도 저장되는 값이 겹치지 않는다. */
  function hashPassword(password, salt) {
    var subtle = window.crypto && window.crypto.subtle;
    if (!subtle) {
      return Promise.reject(new Error("이 브라우저에서는 암호화 기능을 쓸 수 없습니다. HTTPS 주소로 열어 주세요."));
    }
    var enc = new TextEncoder();
    return subtle
      .importKey("raw", enc.encode(password), { name: "PBKDF2" }, false, ["deriveBits"])
      .then(function (key) {
        return subtle.deriveBits(
          {
            name: "PBKDF2",
            salt: enc.encode("moneyplan:" + salt),
            iterations: PBKDF2_ITER,
            hash: "SHA-256",
          },
          key,
          256
        );
      })
      .then(toHex);
  }

  function fmtTime(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    try {
      var parts = new Intl.DateTimeFormat("ko-KR", {
        timeZone: "Asia/Seoul",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).formatToParts(d);
      var got = {};
      parts.forEach(function (p) {
        got[p.type] = p.value;
      });
      if (got.year && got.month && got.day) {
        return got.year + "." + got.month + "." + got.day + " " + (got.hour || "") + ":" + (got.minute || "");
      }
    } catch (e) {
      /* Intl 미지원 시 아래 기본값 */
    }
    return d.toISOString().slice(0, 16).replace("T", " ");
  }

  function setCount(n) {
    if (countEl) countEl.textContent = String(n);
  }

  function makeDeleteFlow(item) {
    var actions = document.createElement("div");
    actions.className = "comment-actions";

    var link = document.createElement("button");
    link.type = "button";
    link.className = "comment-delete";
    link.textContent = "삭제";
    actions.appendChild(link);
    item.appendChild(actions);

    link.addEventListener("click", function () {
      if (item.querySelector("[data-del-form]")) return;
      link.hidden = true;

      var box = document.createElement("form");
      box.className = "comment-del-form";
      box.setAttribute("data-del-form", "1");

      var input = document.createElement("input");
      input.type = "password";
      input.className = "comment-input comment-del-input";
      input.setAttribute("placeholder", "댓글 비밀번호");
      input.setAttribute("autocomplete", "current-password");
      input.setAttribute("aria-label", "삭제용 비밀번호");

      var ok = document.createElement("button");
      ok.type = "submit";
      ok.className = "btn btn-primary";
      ok.textContent = "지우기";

      var cancel = document.createElement("button");
      cancel.type = "button";
      cancel.className = "btn btn-ghost";
      cancel.textContent = "취소";

      var msg = document.createElement("span");
      msg.className = "comment-status";

      box.appendChild(input);
      box.appendChild(ok);
      box.appendChild(cancel);
      box.appendChild(msg);
      actions.appendChild(box);
      input.focus();

      cancel.addEventListener("click", function () {
        box.remove();
        link.hidden = false;
      });

      box.addEventListener("submit", function (e) {
        e.preventDefault();
        var pw = input.value || "";
        if (pw.length < 1) {
          msg.textContent = "비밀번호를 입력해 주세요.";
          msg.className = "comment-status is-error";
          return;
        }
        ok.disabled = true;
        msg.textContent = "지우는 중…";
        msg.className = "comment-status";
        hashPassword(pw, item.getAttribute("data-id"))
          .then(function (hash) {
            return api("/rest/v1/rpc/delete_blog_comment", {
              method: "POST",
              body: JSON.stringify({ comment_id: item.getAttribute("data-id"), pw_hash: hash }),
            });
          })
          .then(function (result) {
            if (result === true) {
              item.remove();
              var left = listEl.querySelectorAll(".comment-item").length;
              setCount(left);
              if (!left && emptyEl) emptyEl.hidden = false;
            } else {
              ok.disabled = false;
              msg.textContent = "비밀번호가 맞지 않습니다.";
              msg.className = "comment-status is-error";
            }
          })
          .catch(function (err) {
            ok.disabled = false;
            msg.textContent = "지우지 못했습니다. 잠시 뒤 다시 시도해 주세요.";
            msg.className = "comment-status is-error";
            if (window.console) console.warn("[comments] delete failed", err);
          });
      });
    });
  }

  function renderItem(c) {
    var li = document.createElement("li");
    li.className = "comment-item";
    li.setAttribute("data-id", c.id);

    var meta = document.createElement("div");
    meta.className = "comment-meta";

    var author = document.createElement("span");
    author.className = "comment-author";
    author.textContent = c.author;

    var time = document.createElement("time");
    time.className = "comment-time";
    time.setAttribute("datetime", c.created_at || "");
    time.textContent = fmtTime(c.created_at);

    meta.appendChild(author);
    meta.appendChild(time);

    var text = document.createElement("p");
    text.className = "comment-text";
    text.textContent = c.content;

    li.appendChild(meta);
    li.appendChild(text);
    makeDeleteFlow(li);
    return li;
  }

  function render(items) {
    listEl.textContent = "";
    items.forEach(function (c) {
      listEl.appendChild(renderItem(c));
    });
    setCount(items.length);
    if (emptyEl) emptyEl.hidden = items.length > 0;
  }

  function load() {
    var q =
      "/rest/v1/blog_comments_public?select=id,author,content,created_at" +
      "&site=eq." + encodeURIComponent(SITE) +
      "&slug=eq." + encodeURIComponent(slug) +
      "&order=created_at.asc&limit=" + LIST_LIMIT;
    return api(q)
      .then(function (items) {
        render(items || []);
        loaded = true;
      })
      .catch(function (err) {
        if (window.console) console.warn("[comments] load failed", err);
        setStatus("댓글을 불러오지 못했습니다. 잠시 뒤 새로고침해 주세요.", "error");
      });
  }

  if (form) {
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var author = (form.elements.author.value || "").trim();
      var password = form.elements.password.value || "";
      var content = (form.elements.content.value || "").trim();

      if (!author) {
        setStatus("닉네임을 입력해 주세요.", "error");
        form.elements.author.focus();
        return;
      }
      if (password.length < 4) {
        setStatus("비밀번호는 4자 이상으로 정해 주세요.", "error");
        form.elements.password.focus();
        return;
      }
      if (!content) {
        setStatus("댓글 내용을 입력해 주세요.", "error");
        form.elements.content.focus();
        return;
      }
      if (content.length > 2000) {
        setStatus("댓글은 2000자까지 쓸 수 있습니다.", "error");
        return;
      }

      submitBtn.disabled = true;
      setStatus("등록 중…");

      var commentId = uuid();
      hashPassword(password, commentId)
        .then(function (hash) {
          return api("/rest/v1/blog_comments", {
            method: "POST",
            headers: { Prefer: "return=minimal" },
            body: JSON.stringify({
              id: commentId,
              site: SITE,
              slug: slug,
              author: author,
              password_hash: hash,
              content: content,
            }),
          });
        })
        .then(function () {
          form.elements.content.value = "";
          form.elements.password.value = "";
          setStatus("댓글을 남겼습니다.", "ok");
          return load();
        })
        .catch(function (err) {
          setStatus("등록하지 못했습니다. 잠시 뒤 다시 시도해 주세요.", "error");
          if (window.console) console.warn("[comments] submit failed", err);
        })
        .then(function () {
          submitBtn.disabled = false;
        });
    });
  }

  load();
})();
