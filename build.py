#!/usr/bin/env python3
"""
moneyplan-blog 정적 사이트 빌더.

- `posts/*.md`  : 마크다운 글 (frontmatter 필수) → /posts/<slug>/index.html
- `pages/*.md`  : 고정 페이지 (frontmatter 필수)  → /<slug>/index.html
- `data/signals.json` : 오늘의 시그널 보드 데이터 (홈 상단)
- `templates/`  : base / index / post / list / page / 404 + partials
- `static/`     : css, js, img (그대로 dist/static 으로 복사)

외부 라이브러리 없이 표준 라이브러리만 사용합니다. (글 썸네일 생성에만 Pillow 선택)
    python3 build.py            # 썸네일 갱신 + dist/ 생성
    python3 build.py --clean    # dist/ 지우고 새로 생성
    python3 build.py --force-thumbs   # 썸네일까지 전부 다시 생성
"""

from __future__ import annotations

import html
import json
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
WEEKDAYS_KO = ["월", "화", "수", "목", "금", "토", "일"]

# --------------------------------------------------------------------------
# 설정
# --------------------------------------------------------------------------


def load_config() -> dict:
    path = ROOT / "site.json"
    if not path.exists():
        sys.exit("site.json 이 없습니다.")
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------
# frontmatter (YAML 부분집합: key: value, [a, b], - item, | 블록)
# --------------------------------------------------------------------------


def _scalar(raw: str):
    s = raw.strip()
    if s == "":
        return ""
    if (s[0] == s[-1]) and s[0] in ("'", '"') and len(s) >= 2:
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_scalar(p) for p in inner.split(",")]
    low = s.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~"):
        return None
    return s


def parse_frontmatter(text: str):
    text = text.replace("\r\n", "\n")
    if not text.startswith("---"):
        return {}, text
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return {}, text
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() in ("---", "..."):
            end = idx
            break
    if end is None:
        return {}, text

    meta: dict = {}
    key = None
    block_mode = None
    block: list = []

    def flush():
        nonlocal key, block_mode, block
        if key is not None:
            if block_mode == "|":
                meta[key] = "\n".join(block).strip()
            elif block_mode == ">":
                meta[key] = " ".join(x.strip() for x in block).strip()
            elif block_mode == "list":
                meta[key] = [b.strip() for b in block if b.strip()]
        key, block_mode, block = None, None, []

    for raw in lines[1:end]:
        if block_mode in ("|", ">"):
            block.append(raw)
            continue
        if block_mode == "list":
            if re.match(r"^\s*-\s+", raw):
                block.append(re.sub(r"^\s*-\s+", "", raw))
                continue
            flush()
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", s)
        if not m:
            continue
        flush()
        key, value = m.group(1), m.group(2)
        if value.strip() in ("|", ">"):
            block_mode = value.strip()
            block = []
        elif value.strip() == "":
            block_mode = "list"
            block = []
        else:
            meta[key] = _scalar(value)
            key = None
    flush()

    body = "\n".join(lines[end + 1:])
    return meta, body


# --------------------------------------------------------------------------
# 마크다운 → HTML (표준 라이브러리만)
# --------------------------------------------------------------------------

_CODE_SPAN = re.compile(r"`([^`\n]+)`")


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def inline(text: str) -> str:
    """인라인 마크다운. 코드 스팬은 먼저 빼두고 나머지를 이스케이프한다."""
    stash: list = []

    def keep_code(m):
        stash.append("<code>%s</code>" % _esc(m.group(1)))
        return "\x00%d\x00" % (len(stash) - 1)

    text = _CODE_SPAN.sub(keep_code, text)
    text = _esc(text)

    def img(m):
        alt, url, title = m.group(1), m.group(2), m.group(3)
        t = ' title="%s"' % _esc(title) if title else ""
        return '<img src="%s" alt="%s"%s loading="lazy" />' % (url, _esc(alt), t)

    def link(m):
        label, url, title = m.group(1), m.group(2), m.group(3)
        t = ' title="%s"' % _esc(title) if title else ""
        ext = ""
        if url.startswith("http") and "moneyplan.ai.kr" not in url:
            ext = ' target="_blank" rel="noopener"'
        return '<a href="%s"%s%s>%s</a>' % (url, t, ext, label)

    text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)", img, text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)", link, text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"~~(.+?)~~", r"<del>\1</del>", text)

    def badge(m):
        parts = [p.strip() for p in m.group(1).split(":")]
        label = parts[0]
        kind = parts[1] if len(parts) > 1 and parts[1] else "neutral"
        return '<span class="badge badge-%s">%s</span>' % (_esc(kind), _esc(label))

    text = re.sub(r"\{badge:([^{}]+)\}", badge, text)

    def restore(m):
        return stash[int(m.group(1))]

    return re.sub(r"\x00(\d+)\x00", restore, text)


def _is_table_sep(line: str) -> bool:
    s = line.strip()
    if "-" not in s:
        return False
    return bool(re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", s))


def _split_row(line: str) -> list:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


# --------------------------------------------------------------------------
# 표 단위(caption)
#
# 행 라벨에 붙은 '(억 원)' 같은 단위는 좁은 화면에서 라벨을 한 글자씩 쪼개
# 표를 세로로 길게 만든다. 그래서 표 바로 위 '단위: 억 원' 줄 한 줄로 올린다.
#   - 글에 `단위: 억 원` 줄이 있으면 그대로 캡션으로 쓴다.
#   - 없으면 첫 열 라벨에서 같은 단위가 두 번 이상 반복될 때 자동으로 올린다.
#   - 캡션과 같은 단위가 행 라벨·열 머리에 붙어 있으면 그 단위만 떼어 낸다.
#     (조 원·억 원처럼 섞인 표, 영업이익률(%)·주당순이익(원)처럼 단위가 다른
#      행은 각자 표기를 남겨 혼동이 없게 한다.)
# --------------------------------------------------------------------------

_UNIT_NAMES = {
    "억원": "억 원", "억 원": "억 원",
    "조원": "조 원", "조 원": "조 원",
    "천원": "천 원", "천 원": "천 원",
    "백만원": "백만 원", "백만 원": "백만 원",
    "만원": "만 원", "만 원": "만 원",
    "원": "원",
    "달러": "달러", "달러/톤": "달러/톤",
    "억달러": "억 달러", "억 달러": "억 달러",
    "만달러": "만 달러", "만 달러": "만 달러",
}

_UNIT_SUFFIX_RE = re.compile(
    r"^(.*\S)\s*\((%s)\)$" % "|".join(
        re.escape(u) for u in sorted(_UNIT_NAMES, key=len, reverse=True)))

_UNIT_PARAGRAPH_RE = re.compile(r"^<p>단위\s*[:：]\s*(.+?)</p>$")

_NUMERIC_CELL_RE = re.compile(
    r"^[-+]?[\d,]+(?:\.\d+)?\s*(?:%|원|억\s*원|조\s*원|억|조|배)?$")

_DATE_CELL_RE = re.compile(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}$")


def _norm_unit(name: str):
    """'(억 원)' 안의 표기를 '억 원' 꼴로 맞춘다."""
    return _UNIT_NAMES.get(name.strip())


def _unit_in_caption(caption: str):
    """캡션 문구에서 뗄 단위 하나를 고른다. 섞여 있으면 None(그대로 둔다)."""
    text = caption
    found = []
    for raw in sorted(_UNIT_NAMES, key=len, reverse=True):
        if raw in text:
            norm = _UNIT_NAMES[raw]
            if norm not in found:
                found.append(norm)
            text = text.replace(raw, " ")
    return found[0] if len(found) == 1 else None


def _table_html(header_line: str, sep_line: str, rows: list,
                unit_text: str | None = None) -> str:
    heads = _split_row(header_line)
    aligns = []
    for cell in _split_row(sep_line):
        c = cell.strip()
        if c.startswith(":") and c.endswith(":"):
            aligns.append("center")
        elif c.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")
    while len(aligns) < len(heads):
        aligns.append("left")

    body = [_split_row(row) for row in rows]

    caption = None
    declared = None
    if unit_text:
        caption = unit_text.strip()
        declared = _unit_in_caption(caption)
    else:
        counts: dict = {}
        for cells in body:
            if not cells:
                continue
            m = _UNIT_SUFFIX_RE.match(cells[0])
            if m:
                norm = _norm_unit(m.group(2))
                counts[norm] = counts.get(norm, 0) + 1
        if counts:
            norm = max(counts, key=lambda k: counts[k])
            if counts[norm] >= 2 and counts[norm] * 2 >= len(body):
                declared = norm
                caption = norm

    def strip_unit(text: str) -> str:
        m = _UNIT_SUFFIX_RE.match(text.strip())
        if m and declared and _norm_unit(m.group(2)) == declared:
            return m.group(1).strip()
        return text

    if declared:
        heads = [strip_unit(h) for h in heads]
        for cells in body:
            if cells:
                cells[0] = strip_unit(cells[0])

    # 숫자만 든 열은 오른쪽 정렬 + 줄바꿈 없음(tabular-nums는 CSS)
    def _is_number(value: str) -> bool:
        v = value.strip().replace("*", "").strip()
        return bool(v) and bool(_NUMERIC_CELL_RE.match(v))

    nums = set()
    for idx in range(len(heads)):
        vals = [c[idx] for c in body if idx < len(c)]
        if len(vals) >= 2 and sum(1 for v in vals if _is_number(v)) >= max(2, int(len(vals) * 0.6)):
            nums.add(idx)

    right = {i for i, a in enumerate(aligns) if a == "right"} | nums

    # 날짜 열도 중간에서 끊기지 않게 한다(2026-12-18 → 2026- / 12- / 18 방지).
    dates = set()
    for idx in range(len(heads)):
        vals = [c[idx].strip() for c in body if idx < len(c)]
        hits = [v for v in vals if _DATE_CELL_RE.match(v)]
        others = [v for v in vals if v and v not in ("-", "—", "–") and not _DATE_CELL_RE.match(v)]
        if hits and not others:
            dates.add(idx)

    def cell_attr(idx):
        if idx == 0:
            # 첫 열은 행 이름이라 정렬 기호가 있어도 왼쪽에 둔다.
            return ""
        a = aligns[idx] if idx < len(aligns) else "left"
        if idx in right:
            a = "right"
        if a == "left":
            return ' class="ta-nowrap"' if idx in dates else ""
        cls = "ta-%s" % a
        if idx in nums or idx in dates:
            cls += " ta-num"
        return ' class="%s"' % cls

    # 첫 열 이름이 짧은 표는 한 줄로 고정한다(날짜·종목명 등).
    # 이름이 긴 표는 고정하지 않고 낱말 단위로만 줄바꿈한다(CSS word-break: keep-all).
    def _plain(text: str) -> str:
        text = re.sub(r"\{badge:([^}:]*)(?::[^}]*)?\}", r"\1", text)
        text = text.replace("*", "").replace("`", "")
        return text.strip()

    first_cells = [_plain(c[0]) for c in body if c]
    tight = bool(first_cells) and max(len(t) for t in first_cells) <= 12
    table_class = "md-table stock-table" + (" first-nowrap" if tight else "")

    out = ['<div class="table-block">']
    if caption:
        out.append('<p class="table-unit">단위: %s</p>' % _esc(caption))
    out.append('<div class="table-wrap"><table class="%s"><thead><tr>' % table_class)
    for idx, h in enumerate(heads):
        out.append("<th%s>%s</th>" % (cell_attr(idx), inline(h)))
    out.append("</tr></thead><tbody>")
    for cells in body:
        out.append("<tr>")
        for idx in range(len(heads)):
            value = cells[idx] if idx < len(cells) else ""
            out.append("<td%s>%s</td>" % (cell_attr(idx), inline(value)))
        out.append("</tr>")
    out.append("</tbody></table></div></div>")
    return "".join(out)


_LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")


def _is_ordered(marker: str) -> bool:
    return bool(re.match(r"^\d", marker))


def _list_html(lines: list, start: int, base_indent: int):
    """들여쓰기 기반 리스트 파서. (html, 다음 인덱스) 반환."""
    first = _LIST_ITEM.match(lines[start])
    ordered = _is_ordered(first.group(2))
    tag = "ol" if ordered else "ul"
    items: list = []
    i = start
    n = len(lines)

    while i < n:
        m = _LIST_ITEM.match(lines[i])
        if not m:
            break
        indent = len(m.group(1))
        same_kind = _is_ordered(m.group(2)) == ordered
        if indent < base_indent:
            break
        if indent == base_indent and not same_kind:
            break  # 다른 종류의 목록은 새 목록으로 시작
        if indent > base_indent:
            sub, i = _list_html(lines, i, indent)
            if items:
                items[-1] = items[-1][: -len("</li>")] + sub + "</li>"
            else:
                items.append("<li>%s</li>" % sub)
            continue

        item = m.group(3)
        task = re.match(r"^\[( |x|X)\]\s+(.*)$", item)
        i += 1
        extra = []
        while i < n and lines[i].strip() and not _LIST_ITEM.match(lines[i]):
            extra.append(lines[i].strip())
            i += 1
        # 빈 줄 하나를 사이에 둔 이어지는 항목
        if i < n and not lines[i].strip():
            j = i
            while j < n and not lines[j].strip():
                j += 1
            nxt = _LIST_ITEM.match(lines[j]) if j < n else None
            if nxt and len(nxt.group(1)) == base_indent and _is_ordered(nxt.group(2)) == ordered:
                i = j

        if task:
            checked = " checked" if task.group(1).lower() == "x" else ""
            html_item = ('<label class="task"><input type="checkbox" disabled%s /> %s</label>'
                         % (checked, inline(task.group(2))))
        else:
            html_item = inline(item)
        if extra:
            html_item += " " + inline(" ".join(extra))
        items.append("<li>%s</li>" % html_item)

    return "<%s>%s</%s>" % (tag, "".join(items), tag), i


# 본문 h2 순번 (목차 앵커 sec-1, sec-2 …). collect()가 글마다 0으로 되돌린다.
_H2_COUNTER = [0]


def md_to_html(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list = []
    i, n = 0, len(lines)

    while i < n:
        line = lines[i]
        s = line.strip()

        if not s:
            i += 1
            continue

        # 코드 블록
        if s.startswith("```"):
            lang = s[3:].strip()
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            cls = ' class="language-%s"' % _esc(lang) if lang else ""
            out.append("<pre><code%s>%s</code></pre>" % (cls, _esc("\n".join(buf))))
            continue

        # 제목
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*$", s)
        if m:
            level = len(m.group(1))
            if level == 1:
                level = 2  # 본문 h1은 페이지 제목이 쓰므로 h2로 내린다
            if level == 2:
                _H2_COUNTER[0] += 1
                out.append('<h2 id="sec-%d">%s</h2>' % (_H2_COUNTER[0], inline(m.group(2))))
            else:
                out.append("<h%d>%s</h%d>" % (level, inline(m.group(2)), level))
            i += 1
            continue

        # 구분선
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            out.append("<hr />")
            i += 1
            continue

        # 표
        if "|" in s and i + 1 < n and _is_table_sep(lines[i + 1]):
            header_line = line
            sep_line = lines[i + 1]
            i += 2
            rows = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(lines[i])
                i += 1
            # 바로 앞 줄이 '단위: 억 원' 한 줄이면 표 캡션으로 올린다.
            unit_text = None
            if out:
                m_unit = _UNIT_PARAGRAPH_RE.match(out[-1].strip())
                if m_unit:
                    unit_text = m_unit.group(1)
                    out.pop()
            out.append(_table_html(header_line, sep_line, rows, unit_text))
            continue

        # 인용
        if s.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>\n%s\n</blockquote>" % md_to_html("\n".join(buf)))
            continue

        # 리스트
        if re.match(r"^(\s*)([-*+]|\d+[.)])\s+", line):
            indent = len(re.match(r"^(\s*)", line).group(1))
            chunk, i = _list_html(lines, i, indent)
            out.append(chunk)
            continue

        # 원본 HTML 블록 (차트 임베드 등) — 빈 줄까지 그대로 통과
        if s.startswith("<"):
            buf = []
            while i < n and lines[i].strip():
                buf.append(lines[i])
                i += 1
            out.append("\n".join(buf))
            continue

        # 문단
        buf = []
        while i < n:
            cur = lines[i]
            if not cur.strip():
                break
            if re.match(r"^(#{1,6})\s", cur.strip()):
                break
            if cur.strip().startswith(("```", ">", "<")):
                break
            if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", cur.strip()):
                break
            if re.match(r"^(\s*)([-*+]|\d+[.)])\s+", cur):
                break
            if "|" in cur and i + 1 < n and _is_table_sep(lines[i + 1]):
                break
            buf.append(cur)
            i += 1
        if not buf:
            buf = [line]
            i += 1
        joined = ""
        for piece in buf:
            hard = piece.endswith("  ")
            joined += inline(piece.rstrip()) + ("<br />\n" if hard else " ")
        out.append("<p>%s</p>" % joined.strip())

    return "\n".join(out)


# --------------------------------------------------------------------------
# 템플릿 ({{name}} 치환)
# --------------------------------------------------------------------------

_TPL_KEY = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def render_template(text: str, mapping: dict, name: str = "template") -> str:
    missing = set()

    def repl(m):
        key = m.group(1)
        if key not in mapping:
            missing.add(key)
            return ""
        return str(mapping[key])

    result = _TPL_KEY.sub(repl, text)
    if missing:
        sys.exit("%s: 템플릿 변수 누락 %s" % (name, sorted(missing)))
    return result


def tpl(name: str) -> str:
    return (ROOT / "templates" / name).read_text(encoding="utf-8")


def partial(name: str, mapping: dict) -> str:
    return render_template(tpl("partials/%s.html" % name), mapping,
                           "partials/%s.html" % name)


# --------------------------------------------------------------------------
# 유틸
# --------------------------------------------------------------------------


def fmt_date(value: str) -> str:
    raw = (value or "").strip().replace(".", "-").replace("/", "-")
    for pattern in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw[: len("2026-01-01 00:00")].strip(), pattern)
        except ValueError:
            continue
        return "%d년 %d월 %d일 (%s)" % (dt.year, dt.month, dt.day, WEEKDAYS_KO[dt.weekday()])
    return value


def iso_date(value: str) -> str:
    raw = (value or "").strip().replace(".", "-").replace("/", "-")
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
    return m.group(0) if m else datetime.now(KST).strftime("%Y-%m-%d")


def rfc822(value: str) -> str:
    d = iso_date(value)
    try:
        dt = datetime.strptime(d, "%Y-%m-%d").replace(hour=8, tzinfo=KST)
    except ValueError:
        dt = datetime.now(KST)
    return dt.strftime("%a, %d %b %Y %H:%M:%S %z")


def plain(text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


def slug_ok(slug: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9\-_]*", slug))


def collect(kind: str) -> list:
    folder = ROOT / kind
    items = []
    if not folder.exists():
        return items
    for path in sorted(folder.glob("*.md")):
        if path.name.startswith("_"):
            continue
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        slug = str(meta.get("slug") or path.stem)
        if not slug_ok(slug):
            slug = re.sub(r"[^a-z0-9\-_]+", "-", slug.lower()).strip("-") or "post"
        _H2_COUNTER[0] = 0
        body_html = md_to_html(body)
        desc = str(meta.get("description") or "").strip()
        if not desc:
            first = re.search(r"<p>(.*?)</p>", body_html, re.S)
            desc = plain(first.group(1))[:150] if first else ""
        items.append({
            "meta": meta,
            "path": path,
            "slug": slug,
            "title": str(meta.get("title") or path.stem),
            "date": str(meta.get("date") or ""),
            "updated": str(meta.get("updated") or ""),
            "description": desc,
            "tags": meta.get("tags") or [],
            "draft": bool(meta.get("draft")) or path.stem.startswith("draft-"),
            "body_html": body_html,
            "summary": _as_list(meta.get("summary")),
            "anchors": parse_anchors(meta.get("anchors")),
            "hook": str(meta.get("hook") or "").strip(),
            "easy": parse_anchors(meta.get("easy")),
            "thumb_alt": str(meta.get("thumb_alt") or "").strip(),
            "faq": parse_faq(meta.get("faq")),
            "toc": re.findall(r'<h2 id="(sec-\d+)">(.*?)</h2>', body_html),
        })
    items.sort(key=lambda it: (iso_date(it["date"]), it["slug"]), reverse=True)
    return items


def _as_list(value) -> list:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value if str(v).strip()]


def parse_faq(value) -> list:
    """faq 항목 '질문 :: 답변' 목록 → [(질문, 답변)]"""
    pairs = []
    for item in _as_list(value):
        if "::" not in item:
            continue
        q, a = item.split("::", 1)
        if q.strip() and a.strip():
            pairs.append((q.strip(), a.strip()))
    return pairs


def parse_anchors(value) -> list:
    """앵커 버튼 목록 '라벨 :: #sec-3' → [(라벨, href)]"""
    pairs = []
    for item in _as_list(value):
        if "::" not in item:
            continue
        label, href = item.split("::", 1)
        label, href = label.strip(), href.strip()
        if label and href:
            pairs.append((label, href))
    return pairs


def summary_html(items: list, anchors: list | None = None) -> str:
    if not items and not anchors:
        return ""
    lis = "".join("<li>%s</li>" % inline(x) for x in items)
    links = ""
    if anchors:
        links = '<div class="tldr-links">%s</div>' % "".join(
            '<a class="tldr-link" href="%s">%s</a>' % (esc(href), esc(label))
            for label, href in anchors)
    return ('<section class="tldr" aria-label="3줄 요약">'
            '<p class="tldr-title">3줄 요약</p><ul>%s</ul>%s</section>' % (lis, links))


def easy_html(items: list, anchors: list | None = None) -> str:
    """히어로 바로 아래 '쉽게 보기' 카드. frontmatter easy: '질문 :: 답' 목록."""
    if not items:
        return ""
    rows = "".join('<div class="easy-item"><p class="easy-q">%s</p><p class="easy-a">%s</p></div>'
                   % (inline(q), inline(a)) for q, a in items)
    links = "".join('<a class="tldr-link" href="%s">%s</a>' % (esc(href), esc(label))
                    for label, href in (anchors or []))
    if links:
        links = '<div class="tldr-links">%s</div>' % links
    return ('<section class="easy" aria-label="쉽게 보기"><p class="easy-title">30초 쉽게 보기</p>'
            '%s%s</section>' % (rows, links))


def hero_html(meta: dict, thumb: str | None) -> str:
    """글 맨 위 쇼츠식 훅 + 지시봉 차트 컷. frontmatter hook 이 있을 때만."""
    hook = str(meta.get("hook") or "").strip()
    if not hook:
        return ""
    figure = ""
    if thumb:
        alt = str(meta.get("thumb_alt") or meta.get("title") or "").strip()
        figure = ('<figure class="post-hero-figure">'
                  '<img src="%s" alt="%s" width="1200" height="630" '
                  'fetchpriority="high" decoding="async" /></figure>'
                  % (esc(thumb), esc(alt)))
    return ('<section class="post-hero" aria-label="글 상단 핵심 카드">'
            '<p class="post-hero-hook">%s</p>%s</section>' % (inline(hook), figure))


def toc_html(toc: list, has_faq: bool, opened: bool = True) -> str:
    entries = list(toc)
    if has_faq:
        entries.append(("faq", "자주 묻는 질문"))
    if len(entries) < 3:
        return ""
    lis = "".join('<li><a href="#%s">%s</a></li>' % (anchor, label) for anchor, label in entries)
    return ('<details class="toc"%s><summary>목차</summary>'
            '<nav aria-label="목차"><ol>%s</ol></nav></details>' % (" open" if opened else "", lis))


def faq_html(pairs: list) -> str:
    if not pairs:
        return ""
    items = "".join(
        '<details class="faq-item"><summary>%s</summary><p>%s</p></details>'
        % (inline(q), inline(a)) for q, a in pairs)
    return '<section class="faq"><h2 id="faq">자주 묻는 질문</h2>%s</section>' % items


def jsonld_script(data: dict) -> str:
    """JSON-LD 를 script 태그로 감싼다.

    중첩 객체의 '}}'가 템플릿 변수/검사(check.py)에 걸리지 않도록 띄워 쓰고(JSON 의미는 같다),
    문자열 속 '</script>' 가 태그를 닫지 못하게 '</' 를 이스케이프한다.
    """
    text = json.dumps(data, ensure_ascii=False).replace("</", "<\\/").replace("}}", "} }")
    return '<script type="application/ld+json">%s</script>' % text


def faq_jsonld(pairs: list) -> str:
    if not pairs:
        return ""
    data = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": html.unescape(plain(inline(q))),
             "acceptedAnswer": {"@type": "Answer", "text": html.unescape(plain(inline(a)))}}
            for q, a in pairs
        ],
    }
    return jsonld_script(data)


def tag_list(tags) -> str:
    if not tags:
        return ""
    if isinstance(tags, str):
        tags = [tags]
    chips = "".join('<span class="chip">#%s</span>' % _esc(str(t)) for t in tags)
    return '<div class="chips">%s</div>' % chips


def write(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def esc(value) -> str:
    return html.escape(str(value), quote=True)


# --------------------------------------------------------------------------
# 페이지 조립
# --------------------------------------------------------------------------


class Site:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.site = cfg["site"]
        self.promo = cfg.get("promo", {})
        self.build_cfg = cfg.get("build", {})
        self.base_url = self.site["url"].rstrip("/")
        self.posts = [p for p in collect("posts")]
        self.published = [p for p in self.posts if not p["draft"]]
        self.pages = collect("pages")
        self.signals = self._signals()
        self.analytics = cfg.get("analytics") or {}

    # -- 애널리틱스 -------------------------------------------------------
    def analytics_snippet(self) -> str:
        """site.json 의 analytics.measurement_id 가 G-XXXX 형태로 설정돼 있으면
        GA4 표준 gtag.js 스니펫을 돌려준다. 없으면 빈 문자열."""
        mid = str(self.analytics.get("measurement_id", "")).strip()
        if not re.match(r"^G-[A-Z0-9]{4,}$", mid):
            return ""
        mid = esc(mid)
        return (
            '<script async src="https://www.googletagmanager.com/gtag/js?id=%s"></script>\n'
            '    <script>\n'
            "      window.dataLayer = window.dataLayer || [];\n"
            "      function gtag(){dataLayer.push(arguments);}\n"
            "      gtag('js', new Date());\n"
            "      gtag('config', '%s');\n"
            '    </script>\n    '
        ) % (mid, mid)

    # -- data -------------------------------------------------------------
    def _signals(self) -> dict:
        path = ROOT / self.build_cfg.get("data_dir", "data") / "signals.json"
        if not path.exists():
            return {"items": [], "updated_at": None, "note": ""}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {"items": [], "updated_at": None, "note": ""}

    # -- 공통 조각 ---------------------------------------------------------
    def header(self, active: str = "") -> str:
        # 상단 메뉴는 site.json 의 nav 로 관리한다(없으면 기본 3개).
        nav_items = self.site.get("nav") or self.cfg.get("nav")
        if not isinstance(nav_items, list) or not nav_items:
            nav_items = [
                {"key": "home", "href": "/", "label": "홈"},
                {"key": "posts", "href": "/posts/", "label": "종목 분석"},
                {"key": "about", "href": "/about/", "label": "블로그 소개"},
            ]
        links = []
        for item in nav_items:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "")
            href = str(item.get("href") or "")
            label = str(item.get("label") or "")
            if not href or not label:
                continue
            links.append('<a href="%s"%s>%s</a>' % (
                esc(href), ' class="active"' if key == active else "", esc(label)))
        return partial("site-header", {
            "site_name": esc(self.site["name"]),
            "site_name_en": esc(self.site.get("name_en", "")),
            "nav_links": "".join(links),
        })

    def stock_search(self, context: str = "home") -> str:
        """내 종목 차트분석기 검색바 (홈 히어로 아래 / 개별 글 하단 박스)."""
        if context == "post":
            uid = "stock-search-post"
            desc = "궁금한 종목을 검색하면 머니캘 차트분석기에서 추세 채널·BOS·Entry Long·손익비를 바로 확인할 수 있습니다."
            hint = "결과를 고르거나 Enter를 누르면 moneycalai.com 차트분석기 새 탭에서 열립니다. 종목명·초성(예: ㅅㅅㅈㅈ → 삼성전자)·6자리 코드 모두 검색됩니다."
        else:
            uid = "stock-search-home"
            desc = "종목명·초성(예: ㅅㅅㅈㅈ → 삼성전자)·6자리 코드로 검색해 머니캘 차트분석기에서 바로 차트를 열어 보세요."
            hint = "결과를 고르거나 Enter를 누르면 moneycalai.com 차트분석기 새 탭에서 열립니다. 예: 삼성전자, 005930, ㅅㅅㅈㅈ"
        return partial("stock-search", {
            "search_id": uid,
            "search_list_id": uid + "-list",
            "search_desc": esc(desc),
            "search_placeholder": "종목명 또는 6자리 코드 (예: 삼성전자, 005930)",
            "search_button": "차트 분석",
            "search_hint": esc(hint),
        })

    def banner(self) -> str:
        p = self.promo
        return partial("banner-top", {
            "promo_name": esc(p.get("name", "MoneyCal AI")),
            "promo_url": esc(p.get("url", "#")),
            "promo_line": esc(p.get("line", "")),
            "promo_cta": esc(p.get("cta", "자세히 보기")),
        })

    def cta(self, heading: str = "") -> str:
        p = self.promo
        return partial("cta-moneycal", {
            "cta_heading": esc(heading or "매일 아침, 내 종목 신호를 캘린더로"),
            "promo_name": esc(p.get("name", "MoneyCal AI")),
            "promo_url": esc(p.get("url", "#")),
            "promo_line": esc(p.get("line", "")),
            "promo_cta": esc(p.get("cta", "무료로 시작하기")),
        })

    def footer(self) -> str:
        return partial("site-footer", {
            "site_name": esc(self.site["name"]),
            "year": datetime.now(KST).year,
            "email": esc(self.site.get("email", "")),
            "promo_name": esc(self.promo.get("name", "MoneyCal AI")),
            "promo_url": esc(self.promo.get("url", "#")),
        })

    def page(self, template: str, ctx: dict, *, title: str, description: str,
             path: str, active: str = "", og_type: str = "website",
             extra_head: str = "", jsonld: str = "",
             og_image: str | None = None,
             og_extra: str = "",
             robots: str = "index,follow,max-image-preview:large,max-snippet:-1") -> str:
        ctx = dict(ctx)
        analytics = self.analytics_snippet()
        if analytics:
            extra_head = analytics + extra_head
        image_url = og_image or "/static/img/og-cover.png"
        if image_url.startswith("/"):
            image_url = self.base_url + image_url
        ctx.update({
            "html_lang": esc(self.site.get("lang", "ko")),
            "title": esc(title),
            "meta_description": esc(description),
            "author": esc(self.site.get("author", "")),
            "canonical": esc(self.base_url + path),
            "robots": esc(robots),
            "og_type": og_type,
            "og_locale": esc(self.site.get("locale", "ko_KR")),
            "og_title": esc(title),
            "og_description": esc(description),
            "og_image": esc(image_url),
            "og_extra": og_extra,
            "site_name": esc(self.site["name"]),
            "theme_color": esc(self.site.get("theme_color", "#2a554a")),
            "favicon_href": "/static/img/favicon.svg",
            "css_href": "/static/css/style.css?v=12",
            "js_href": "/static/js/main.js?v=3",
            "header": self.header(active),
            "banner_top": self.banner(),
            "footer": self.footer(),
            "extra_head": extra_head,
            "jsonld": jsonld,
        })
        body = render_template(tpl(template), ctx, template)
        return render_template(tpl("base.html"), {"body": body, **ctx}, "base.html")

    # -- 썸네일 -----------------------------------------------------------
    @staticmethod
    def thumb(slug: str, meta: dict | None = None) -> str | None:
        """글 썸네일 경로. frontmatter `thumb` 이 있으면 그것을 우선한다."""
        custom = str((meta or {}).get("thumb") or "").strip()
        if custom:
            rel = custom.lstrip("/")
            if (ROOT / rel).exists():
                return "/" + rel
        rel = "static/img/thumbs/%s.png" % slug
        return ("/" + rel) if (ROOT / rel).exists() else None

    # -- 목록 카드 ---------------------------------------------------------
    def cards(self, posts: list) -> str:
        if not posts:
            return ""
        out = ['<div class="post-list">']
        for post in posts:
            tags = ""
            if post["tags"]:
                tags = '<div class="chips">%s</div>' % "".join(
                    '<span class="chip">#%s</span>' % _esc(str(t)) for t in post["tags"][:3])
            thumb = self.thumb(post["slug"], post.get("meta"))
            if thumb:
                thumb_html = (
                    '<div class="post-card-thumb"><img src="%s" alt="%s" '
                    'width="1200" height="630" loading="lazy" /></div>'
                    % (esc(thumb), esc(post["title"])))
            else:
                thumb_html = ""
            out.append(partial("post-card", {
                "post_url": "/posts/%s/" % post["slug"],
                "post_thumb": thumb_html,
                "post_title": esc(post["title"]),
                "post_desc": esc(post["description"]),
                "post_date": esc(fmt_date(post["date"])),
                "post_tags": tags,
            }))
        out.append("</div>")
        return "".join(out)

    # -- 관련글 추천 ------------------------------------------------------
    _RELATED_STOP = {
        "주가", "주가전망", "전망", "실적", "배당", "목표주가", "분석", "주식", "종목",
        "테마", "시그널", "매수", "매도", "재무제표", "밸류에이션",
        "1분기", "2분기", "3분기", "4분기",
    }

    @classmethod
    def _related_tokens(cls, post: dict) -> set:
        """태그를 낱말 단위로 쪼개 관련도 비교에 쓸 토큰 집합을 만든다."""
        tokens = set()
        for tag in _as_list(post.get("tags")):
            for chunk in re.split(r"[\s,/·|()+]+", str(tag).lower()):
                tok = chunk.strip(".,'\"[]()")
                if len(tok) >= 2 and tok not in cls._RELATED_STOP:
                    tokens.add(tok)
        return tokens

    @staticmethod
    def _token_partial(a: str, b: str) -> bool:
        """HBM4·HBM4E 처럼 영문·숫자 토큰이 한쪽을 포함하면 같은 주제로 본다."""
        if a == b or not (a.isascii() and b.isascii()):
            return False
        return min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a))

    def related_posts(self, post: dict, limit: int = 4) -> list:
        """태그가 겹치는 글을 먼저 고르고, 모자라면 최신 글로 채워 3~4편을 돌려준다."""
        mine = self._related_tokens(post)
        scored = []
        for cand in self.published:
            if cand["slug"] == post["slug"]:
                continue
            theirs = self._related_tokens(cand)
            shared = mine & theirs
            score = 3 * len(shared)
            for a in mine - shared:
                for b in theirs - shared:
                    if self._token_partial(a, b):
                        score += 1
            scored.append((score, iso_date(cand["date"]), cand["slug"], cand))
        scored.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
        return [row[3] for row in scored[:limit]]

    def related_section(self, post: dict, limit: int = 4) -> str:
        picks = self.related_posts(post, limit=limit)
        if not picks:
            return ""
        cards = []
        for cand in picks:
            thumb = self.thumb(cand["slug"], cand.get("meta"))
            thumb_html = ""
            if thumb:
                thumb_html = (
                    '<div class="related-card-thumb"><img src="%s" alt="%s" '
                    'width="1200" height="630" loading="lazy" /></div>'
                    % (esc(thumb), esc(cand["title"])))
            cards.append(
                '<article class="related-card">'
                '<a class="related-card-link" href="/posts/%s/">'
                '%s'
                '<div class="related-card-body">'
                '<p class="related-card-date"><time datetime="%s">%s</time></p>'
                '<h3 class="related-card-title">%s</h3>'
                '<p class="related-card-desc">%s</p>'
                '</div></a></article>'
                % (esc(cand["slug"]), thumb_html, esc(iso_date(cand["date"])),
                   esc(fmt_date(cand["date"])), esc(cand["title"]), esc(cand["description"])))
        return partial("related-posts", {"related_cards": "".join(cards)})

    def signal_board(self) -> str:
        data = self.signals or {}
        items = data.get("items") or []
        rows = []
        for idx, item in enumerate(items, start=1):
            if isinstance(item, dict):
                name = esc(item.get("name", ""))
                code = esc(item.get("code", ""))
                signals = item.get("signals")
                note = esc(item.get("note", ""))
            else:
                name, code, note = esc(str(item)), "", ""
                signals = None
            sig_html = ""
            if isinstance(signals, (int, float)):
                sig_html = '<span class="badge badge-pos">신호 %s</span>' % signals
            elif signals:
                sig_html = " ".join(
                    '<span class="badge badge-neutral">%s</span>' % _esc(str(s)) for s in signals)
            rows.append(
                '<li class="signal-row"><span class="signal-rank">%02d</span>'
                '<span class="signal-name">%s%s</span>%s<span class="signal-note">%s</span></li>'
                % (idx, name, (' <span class="signal-code">%s</span>' % code) if code else "",
                   sig_html, note))
        updated = data.get("updated_at")
        source = str(data.get("source", "KIS 시그널 스캐너"))
        meta = source if not updated else "%s · 갱신 %s" % (source, fmt_date(str(updated)[:10]))
        if rows:
            board = '<ul class="signal-list">%s</ul>' % "".join(rows)
        else:
            board = (
                '<div class="signal-empty">'
                '<strong>시그널 보드 준비 중입니다</strong>'
                '<p>매일 오전 KIS 시그널 스캔에서 신호가 많이 잡힌 종목을 이 자리에 올립니다. '
                '그중 <em>흑자</em>·<em>매출 성장률</em>·<em>산업 성장률</em>이 높고 '
                '<em>부채비율 100% 이하</em>인 종목을 골라 하루 한 편씩 분석합니다.</p>'
                '</div>')
        return partial("signal-board", {
            "signal_rows": board,
            "signal_meta": esc(meta),
        })


# --------------------------------------------------------------------------
# 빌드
# --------------------------------------------------------------------------


def build(site: Site):
    cfg = site.build_cfg
    out_dir = ROOT / cfg.get("out_dir", "dist")
    static_dir = ROOT / cfg.get("static_dir", "static")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    # static 복사
    if static_dir.exists():
        shutil.copytree(static_dir, out_dir / "static")

    posts = site.published
    latest = posts[:8]

    # ---- 홈 -------------------------------------------------------------
    home_html = site.page(
        "index.html",
        {
            "signal_board": site.signal_board(),
            "latest_cards": site.cards(latest),
            "latest_empty": (
                '<div class="empty-state">'
                '<strong>첫 분석 글을 준비하고 있습니다</strong>'
                '<p>곧 매일 한 종목씩 재무제표로 검증한 분석 글이 올라옵니다. '
                '먼저 <a href="/about/">블로그 소개</a>를 읽어 보세요.</p>'
                '</div>' if not latest else ""),
            "more_link": '<a class="more-link" href="/posts/">전체 분석 글 보기 →</a>' if len(posts) > 8 else "",
            "cta_block": site.cta(),
            "site_tagline": esc(site.site.get("tagline", "")),
            "site_description": esc(site.site.get("description", "")),
            "post_count": len(posts),
            "stock_search_home": site.stock_search("home"),
        },
        title="%s — %s" % (site.site["name"], site.site.get("tagline", "")),
        description=site.site.get("description", ""),
        path="/",
        active="home",
    )
    write(out_dir / "index.html", home_html)

    # ---- 글 -------------------------------------------------------------
    for idx, post in enumerate(posts):
        newer = posts[idx - 1] if idx > 0 else None
        older = posts[idx + 1] if idx + 1 < len(posts) else None
        prev_next = []
        if newer:
            prev_next.append('<a class="pn-next" href="/posts/%s/"><span>최신 글</span><strong>%s</strong></a>'
                             % (newer["slug"], esc(newer["title"])))
        if older:
            prev_next.append('<a class="pn-prev" href="/posts/%s/"><span>이전 글</span><strong>%s</strong></a>'
                             % (older["slug"], esc(older["title"])))
        thumb = site.thumb(post["slug"], post.get("meta"))
        og_image = (site.base_url + thumb) if thumb else None
        image_url = og_image or (site.base_url + "/static/img/og-cover.png")
        post_url = site.base_url + "/posts/%s/" % post["slug"]
        published = iso_date(post["date"])
        modified = iso_date(post["updated"] or post["date"])
        post_tags = _as_list(post["tags"])
        hero = hero_html(post["meta"], thumb)
        easy = easy_html(post.get("easy"), post.get("anchors"))
        if hero:
            # 히어로 글이면 훅·차트 컷을 제목 바로 아래 두고, 설명·태그는 3줄 요약 뒤로 내린다.
            post_hero = hero
            post_lede_block = ""
            post_after_summary = ('<div class="post-head-tail"><p class="post-lede">%s</p>%s</div>'
                                  % (esc(post["description"]), tag_list(post["tags"])))
            post_class = "post has-hero"
        else:
            post_hero = ""
            post_lede_block = ('<p class="post-lede">%s</p>\n      %s'
                               % (esc(post["description"]), tag_list(post["tags"])))
            post_after_summary = ""
            post_class = "post"
        post_body = post["body_html"]
        post_summary = summary_html(post["summary"], None if easy else post.get("anchors"))
        if easy:
            # 쉬운 글 → 차트 → (숫자 요약) → 실적 → 깊은 자료. 설명·태그는 글 끝으로 보낸다.
            cut = post_body.find('<p class="level">', post_body.find('<p class="level">') + 1)
            if cut > 0:
                post_body = post_body[:cut] + post_summary + post_body[cut:]
                post_summary = ""
            post_body += post_after_summary
            post_after_summary = ""
        article_ld = {
            "@context": "https://schema.org",
            "@type": "BlogPosting",
            "@id": post_url + "#article",
            "url": post_url,
            "headline": post["title"],
            "description": post["description"],
            "datePublished": published,
            "dateModified": modified,
            "author": {
                "@type": "Person",
                "name": site.site.get("author", ""),
                "url": site.base_url + "/about/",
            },
            "publisher": {
                "@type": "Organization",
                "name": site.site["name"],
                "url": site.base_url + "/",
                "logo": {
                    "@type": "ImageObject",
                    "url": site.base_url + "/static/img/og-cover.png",
                    "width": 1200,
                    "height": 630,
                },
            },
            "image": [{
                "@type": "ImageObject",
                "url": image_url,
                "width": 1200,
                "height": 630,
            }],
            "mainEntityOfPage": {"@type": "WebPage", "@id": post_url},
            "inLanguage": "ko-KR",
            "articleSection": "종목 분석",
            "keywords": ", ".join(str(t) for t in post_tags),
            "isPartOf": {"@type": "Blog", "name": site.site["name"], "url": site.base_url + "/"},
        }
        breadcrumb_ld = {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "홈", "item": site.base_url + "/"},
                {"@type": "ListItem", "position": 2, "name": "종목 분석", "item": site.base_url + "/posts/"},
                {"@type": "ListItem", "position": 3, "name": post["title"], "item": post_url},
            ],
        }
        article_meta_lines = [
            '<meta property="article:published_time" content="%s" />' % published,
            '<meta property="article:modified_time" content="%s" />' % modified,
            '<meta property="article:section" content="종목 분석" />',
        ] + ['<meta property="article:tag" content="%s" />' % esc(str(t)) for t in post_tags]
        page_html = site.page(
            "post.html",
            {
                "post_class": post_class,
                "post_title": esc(post["title"]),
                "post_description": esc(post["description"]),
                "post_date": esc(fmt_date(post["date"])),
                "post_date_iso": esc(published),
                "post_updated": ("수정 " + esc(fmt_date(post["updated"]))) if post["updated"] else "",
                "post_tags": tag_list(post["tags"]),
                "post_hero": post_hero,
                "post_lede_block": post_lede_block,
                "post_after_summary": post_after_summary,
                "post_easy": easy,
                "post_summary": post_summary,
                "post_toc": toc_html(post["toc"], bool(post["faq"]), opened=not easy),
                "post_body": post_body,
                "post_faq": faq_html(post["faq"]),
                "stock_search_post": site.stock_search("post"),
                "cta_block": site.cta(),
                "prev_next": ('<nav class="post-nav">%s</nav>' % "".join(prev_next)) if prev_next else "",
                "related_posts": site.related_section(post),
                "comments": partial("comments", {"comment_slug": esc(post["slug"])}),
            },
            title="%s | %s" % (post["title"], site.site["name"]),
            description=post["description"],
            path="/posts/%s/" % post["slug"],
            active="posts",
            og_type="article",
            og_image=og_image,
            og_extra="\n    ".join(article_meta_lines),
            extra_head=jsonld_script(article_ld) + jsonld_script(breadcrumb_ld) + faq_jsonld(post["faq"]),
        )
        write(out_dir / "posts" / post["slug"] / "index.html", page_html)

    # ---- 전체 글 목록 ----------------------------------------------------
    if posts:
        by_year: dict = {}
        for post in posts:
            by_year.setdefault(iso_date(post["date"])[:4], []).append(post)
        groups = []
        for year in sorted(by_year, reverse=True):
            items = "".join(
                '<li><a href="/posts/%s/">%s</a><time>%s</time></li>'
                % (p["slug"], esc(p["title"]), iso_date(p["date"])) for p in by_year[year])
            groups.append('<section class="archive-year"><h2>%s</h2><ul>%s</ul></section>' % (year, items))
        list_body = "".join(groups)
    else:
        list_body = ('<div class="empty-state"><strong>아직 발행된 글이 없습니다</strong>'
                     '<p>첫 분석 글이 올라오면 이곳에 날짜순으로 쌓입니다.</p></div>')
    write(out_dir / "posts" / "index.html", site.page(
        "list.html",
        {"list_body": list_body, "cta_block": site.cta()},
        title="종목 분석 전체 보기 | %s" % site.site["name"],
        description="KIS 시그널에서 잡힌 종목을 재무제표로 검증한 분석 글 전체 목록입니다.",
        path="/posts/",
        active="posts",
    ))

    # ---- 고정 페이지 -----------------------------------------------------
    # frontmatter 에 wide: true 가 있으면 넓은(1060px) 페이지 템플릿으로 그린다.
    for page_item in site.pages:
        page_template = "page-wide.html" if page_item["meta"].get("wide") else "page.html"
        write(out_dir / page_item["slug"] / "index.html", site.page(
            page_template,
            {
                "page_title": esc(page_item["title"]),
                "page_body": page_item["body_html"],
                "cta_block": site.cta(),
            },
            title="%s | %s" % (page_item["title"], site.site["name"]),
            description=page_item["description"],
            path="/%s/" % page_item["slug"],
            active=page_item["slug"],
        ))

    # ---- 404 ------------------------------------------------------------
    write(out_dir / "404.html", site.page(
        "404.html",
        {"home_url": "/"},
        title="페이지를 찾을 수 없습니다 | %s" % site.site["name"],
        description="요청하신 페이지가 없습니다.",
        path="/404.html",
        robots="noindex,follow",
    ))

    # ---- 검색 인덱스 ------------------------------------------------------
    search_index = [{
        "title": p["title"],
        "url": "/posts/%s/" % p["slug"],
        "date": iso_date(p["date"]),
        "tags": [str(t) for t in (p["tags"] or [])],
        "desc": p["description"],
        "summary": " ".join(str(s) for s in (p["summary"] or [])),
    } for p in posts]
    write(out_dir / "search-index.json",
          json.dumps(search_index, ensure_ascii=False))

    # ---- RSS ------------------------------------------------------------
    items = "".join(
        "<item><title>%s</title><link>%s/posts/%s/</link><guid isPermaLink=\"true\">%s/posts/%s/</guid>"
        "<pubDate>%s</pubDate><description>%s</description></item>" % (
            esc(p["title"]), site.base_url, p["slug"], site.base_url, p["slug"],
            rfc822(p["date"]), esc(p["description"]))
        for p in posts[:20])
    rss = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
           '<title>%s</title><link>%s/</link><description>%s</description>'
           '<language>ko</language><lastBuildDate>%s</lastBuildDate>'
           '<atom:link href="%s/rss.xml" rel="self" type="application/rss+xml"/>%s'
           '</channel></rss>' % (
               esc(site.site["name"]), site.base_url, esc(site.site.get("description", "")),
               rfc822(datetime.now(KST).strftime("%Y-%m-%d")), site.base_url, items))
    write(out_dir / "rss.xml", rss)

    # ---- sitemap / robots ------------------------------------------------
    urls = [(site.base_url + "/", datetime.now(KST).strftime("%Y-%m-%d"), "1.0")]
    urls.append((site.base_url + "/posts/", datetime.now(KST).strftime("%Y-%m-%d"), "0.8"))
    for p in site.pages:
        urls.append((site.base_url + "/%s/" % p["slug"], iso_date(p["updated"] or p["date"]), "0.6"))
    for p in posts:
        urls.append((site.base_url + "/posts/%s/" % p["slug"], iso_date(p["updated"] or p["date"]), "0.9"))
    body = "".join(
        "<url><loc>%s</loc><lastmod>%s</lastmod><priority>%s</priority></url>" % u for u in urls)
    write(out_dir / "sitemap.xml",
          '<?xml version="1.0" encoding="UTF-8"?>\n'
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>' % body)
    write(out_dir / "robots.txt",
          "User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % site.base_url)

    # ---- Cloudflare Pages 헤더 ------------------------------------------
    write(out_dir / "_headers", (
        "/*\n"
        "  X-Content-Type-Options: nosniff\n"
        "  Referrer-Policy: strict-origin-when-cross-origin\n"
        "  X-Frame-Options: SAMEORIGIN\n"
        "\n"
        "/static/*\n"
        "  Cache-Control: public, max-age=86400\n"
        "\n"
        "/rss.xml\n"
        "  Content-Type: application/rss+xml; charset=utf-8\n"
    ))

    # ---- Cloudflare Pages 리디렉션 --------------------------------------
    # 2026-12 이전 워드프레스 시절 주소를 지금 살아 있는 페이지로 보낸다.
    # 개별 옛 글 주소(슬러그에 한글)는 같은 주제의 글이 없어 그대로 404로 둔다.
    write(out_dir / "_redirects", (
        "# 옛 워드프레스 목록·피드 주소 → 현재 페이지\n"
        "/category/*  /posts/  301\n"
        "/page/*  /posts/  301\n"
        "/feed/  /rss.xml  301\n"
        "/feed/*  /rss.xml  301\n"
        "/tag/*  /posts/  301\n"
        "/author/*  /about/  301\n"
    ))

    print("built %d posts, %d pages → %s" % (len(posts), len(site.pages),
                                             out_dir.relative_to(ROOT)))


def generate_thumbnails(posts: list) -> None:
    """scripts/gen_thumbs.py 로 글 썸네일을 (증분) 생성한다.

    Pillow 나 한글 폰트가 없으면 경고만 남기고 빌드는 그대로 진행한다.
    """
    path = ROOT / "scripts" / "gen_thumbs.py"
    if not path.exists():
        return
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("gen_thumbs", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = module.generate_all(posts, force=("--force-thumbs" in sys.argv))
    except Exception as exc:  # 썸네일 실패가 빌드를 막지 않게
        print("[thumb] 경고: 썸네일 생성 실패: %s (계속 진행)" % exc, file=sys.stderr)
        return
    if result:
        made, skipped, failed = result
        if made or failed:
            print("thumbs: %d개 생성, %d개 유지, %d개 실패" % (made, skipped, failed))


def sync_paper_trading() -> None:
    """scripts/sync_paper_trading.py 로 pages/paper-trading.md 를 실제 state.json 에서 다시 만든다.

    state.json 이 없거나 실패하면 경고만 남기고 기존 페이지를 그대로 빌드한다.
    """
    path = ROOT / "scripts" / "sync_paper_trading.py"
    if not path.exists():
        return
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("sync_paper_trading", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        changed = module.sync()
    except Exception as exc:  # 성적표 동기화 실패가 블로그 빌드를 막지 않게
        print("[paper-trading] 경고: 성적표 동기화 실패: %s (기존 페이지 유지)" % exc, file=sys.stderr)
        return
    if changed:
        print("paper-trading: state.json → pages/paper-trading.md 갱신")


def main():
    cfg = load_config()
    sync_paper_trading()
    site = Site(cfg)
    generate_thumbnails(site.published)
    build(site)


if __name__ == "__main__":
    main()
