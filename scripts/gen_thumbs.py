#!/usr/bin/env python3
"""머니플랜 통일 썸네일 생성기.

글마다 같은 디자인(딥 틸 그라데이션 + 우측 상단 원형 장식 + 민트 차트 배지)에
제목 글자만 바꿔 1200x630 PNG 를 만듭니다.

    python3 scripts/gen_thumbs.py            # 제목이 바뀌었거나 파일이 없을 때만 생성
    python3 scripts/gen_thumbs.py --force    # 전체 재생성

- 제목: posts/*.md frontmatter 의 title
- 출력: static/img/thumbs/<slug>.png
- 기록: static/img/thumbs/.manifest.json (slug -> title, 디자인 버전)
- build.py 가 실행될 때 자동으로 호출되므로, 새 글을 쓰고 `python3 build.py` 만
  돌리면 썸네일도 함께 갱신됩니다. Pillow 가 없으면 경고만 내고 넘어갑니다.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent
POSTS_DIR = ROOT / "posts"
THUMB_DIR = ROOT / "static" / "img" / "thumbs"
MANIFEST_PATH = THUMB_DIR / ".manifest.json"

W, H = 1200, 630
SS = 2  # 슈퍼샘플링 배율 (2배로 그린 뒤 축소 → 글자·모서리 선명)

# 디자인을 손보면 이 값을 올려서 전체 재생성을 유도합니다.
DESIGN_VERSION = "1"

# 브랜드 색
BG_TOP = (26, 58, 48)        # #1a3a30
BG_BOTTOM = (42, 85, 74)     # #2a554a
DISC = (60, 116, 99)         # 우측 상단 원형 장식
DISC_ALPHA = 34
RING_ALPHA = 0
GLOW = (29, 158, 117)        # 민트 글로우
MINT = (29, 158, 117)        # #1d9e75 배지
LABEL_KOR = (127, 215, 184)  # 배지 옆 작은 글씨
TITLE_KOR = (255, 255, 255)
RULE_KOR = (255, 255, 255)
DOMAIN_KOR = (206, 224, 216)

# 레이아웃 (1x 기준)
MARGIN_X = 88
BADGE_SIZE = 76
BADGE_Y = 84
BADGE_RADIUS = 22
LABEL_GAP = 22
LABEL_SIZE = 27
TITLE_AREA_TOP = 206
TITLE_AREA_H = 300
TITLE_MAX_W = W - MARGIN_X * 2
TITLE_SIZES = [76, 72, 68, 64, 60, 56, 52, 48, 44, 40]
LINE_HEIGHT = 1.32
RULE_Y = 528
RULE_W = 200
DOMAIN_Y = 552
DOMAIN_SIZE = 29
LABEL_TEXT = "시그널 종목 분석"
DOMAIN_TEXT = "moneyplan.ai.kr"

# 한글이 깨지지 않는 폰트를 우선순위대로 찾습니다.
BOLD_FONTS = [
    SCRIPT_DIR / "fonts" / "NotoSansKR-Bold.ttf",
    Path("/usr/share/fonts/opentype/noto/NotoSansCJKkr-Bold.otf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    Path("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),
    Path("/usr/share/fonts/truetype/pretendard/Pretendard-Bold.otf"),
    Path("/workspace/build-pdf/fonts/NotoSansKR-Bold.ttf"),
    Path("/Library/Fonts/NotoSansKR-Bold.otf"),
    Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
]
REGULAR_FONTS = [
    SCRIPT_DIR / "fonts" / "NotoSansKR-Regular.ttf",
    Path("/usr/share/fonts/opentype/noto/NotoSansCJKkr-Regular.otf"),
    Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"),
    Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
    Path("/usr/share/fonts/truetype/pretendard/Pretendard-Regular.otf"),
    Path("/workspace/build-pdf/fonts/NotoSansKR-Regular.ttf"),
    Path("/Library/Fonts/NotoSansKR-Regular.otf"),
]

_font_cache: dict = {}


def _pick_font(candidates) -> Path | None:
    for path in candidates:
        if path.exists():
            return path
    return None


def _covers_hangul(font) -> bool:
    """폰트가 한글 음절을 실제 글자로 갖고 있는지 확인한다.

    두부(tofu) 박스와 비교해 같은 그림이면 한글이 없는 폰트로 본다.
    """
    try:
        a = font.getmask("\uac00")  # 가
        b = font.getmask("\ue000")  # 사용자 영역 문자(보통 없음)
        return bytes(a) != bytes(b) and a.getbbox() is not None
    except Exception:
        return False


def load_font(size: int, bold: bool = True):
    """한글이 되는 폰트를 크기별로 불러온다. 없으면 None."""
    from PIL import ImageFont

    key = (size, bold)
    if key in _font_cache:
        return _font_cache[key]

    order = [(BOLD_FONTS, True), (REGULAR_FONTS, False)] if bold else [(REGULAR_FONTS, False)]
    for pool, _ in order:
        path = _pick_font(pool)
        if not path:
            continue
        try:
            font = ImageFont.truetype(str(path), size)
        except Exception:
            continue
        if _covers_hangul(font):
            _font_cache[key] = font
            return font

    # 마지막 시도: 아무 폰트나 (한글이 깨질 수 있음)
    path = _pick_font(BOLD_FONTS) or _pick_font(REGULAR_FONTS)
    if path:
        try:
            font = ImageFont.truetype(str(path), size)
            _font_cache[key] = font
            return font
        except Exception:
            pass
    _font_cache[key] = None
    return None


# --------------------------------------------------------------------------
# 줄바꿈 (균형 잡힌 2~3줄)
# --------------------------------------------------------------------------


def _tokens(text: str, font, max_w: float) -> list:
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    out: list = []
    for word in words:
        if font.getlength(word) <= max_w or len(word) == 1:
            out.append(word)
            continue
        cur = ""
        for ch in word:
            if cur and font.getlength(cur + ch) > max_w:
                out.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            out.append(cur)
    return out


def wrap_balanced(text: str, font, max_w: float, max_lines: int = 3):
    """줄마다 폭이 고르게 나뉘도록 토큰을 배치한다. 불가능하면 None."""
    toks = _tokens(text, font, max_w)
    n = len(toks)
    if n == 0:
        return []

    widths: dict = {}

    def width(i: int, j: int) -> float:
        key = (i, j)
        if key not in widths:
            widths[key] = font.getlength(" ".join(toks[i:j]))
        return widths[key]

    INF = float("inf")
    best = [[INF] * (max_lines + 1) for _ in range(n + 1)]
    cut = [[0] * (max_lines + 1) for _ in range(n + 1)]
    for k in range(max_lines + 1):
        best[n][k] = 0.0

    for i in range(n - 1, -1, -1):
        for k in range(1, max_lines + 1):
            j = i + 1
            while j <= n:
                w = width(i, j)
                if w > max_w:
                    break
                sub = best[j][k - 1]
                if sub < INF:
                    slack = max_w - w
                    cost = sub + slack * slack
                    if cost < best[i][k]:
                        best[i][k] = cost
                        cut[i][k] = j
                j += 1

    best_k, best_cost = 0, INF
    for k in range(1, max_lines + 1):
        if best[0][k] < best_cost:
            best_k, best_cost = k, best[0][k]
    if not best_k or best_cost == INF:
        return None

    lines, i, k = [], 0, best_k
    while i < n:
        j = cut[i][k]
        if j <= i:
            return None
        lines.append(" ".join(toks[i:j]))
        i, k = j, k - 1
    return lines


def fit_title(text: str, max_w: float, max_h: float):
    """제목이 영역에 들어가는 가장 큰 폰트 크기를 고른다."""
    for size in TITLE_SIZES:
        font = load_font(size)
        if font is None:
            return None, None
        lines = wrap_balanced(text, font, max_w, max_lines=3)
        if not lines:
            continue
        lh = size * LINE_HEIGHT
        if len(lines) * lh <= max_h:
            return font, (lines, lh)
    font = load_font(TITLE_SIZES[-1])
    lines = wrap_balanced(text, font, max_w, max_lines=3) or [text]
    return font, (lines, TITLE_SIZES[-1] * LINE_HEIGHT)


# --------------------------------------------------------------------------
# 그리기
# --------------------------------------------------------------------------


def _gradient(size):
    from PIL import Image

    w, h = size
    try:
        import numpy as np
    except ImportError:
        np = None

    if np is not None:
        ys = np.linspace(0.0, 1.0, h, dtype=np.float32).reshape(h, 1, 1)
        top = np.array(BG_TOP, dtype=np.float32).reshape(1, 1, 3)
        bottom = np.array(BG_BOTTOM, dtype=np.float32).reshape(1, 1, 3)
        rows = top + (bottom - top) * ys
        arr = np.repeat(rows, w, axis=1).astype(np.uint8)
        return Image.fromarray(arr, "RGB").convert("RGBA")

    # numpy 가 없으면 1px 짜리 세로 그라데이션을 늘려 쓴다.
    strip = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        strip.putpixel((0, y), tuple(round(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t)
                                    for i in range(3)))
    return strip.resize((w, h), Image.BILINEAR).convert("RGBA")


def _badge_icon(draw, x: float, y: float, size: float, scale: float):
    """배지 안의 상승 차트 아이콘 (흰 선)."""
    sw = max(2, round(4.6 * scale))
    pts = [(0.26, 0.68), (0.42, 0.52), (0.55, 0.60), (0.76, 0.34)]
    line = [(x + px * size, y + py * size) for px, py in pts]
    draw.line(line, fill=(255, 255, 255, 255), width=sw, joint="curve")
    r = 0.075 * size
    draw.ellipse([line[-1][0] - r, line[-1][1] - r, line[-1][0] + r, line[-1][1] + r],
                 fill=(255, 255, 255, 255))


def render(title: str):
    """제목 하나로 썸네일 이미지를 만든다 (PIL Image 반환)."""
    from PIL import Image, ImageDraw

    s = SS
    img = _gradient((W * s, H * s))

    # 장식(원형)은 반투명 레이어에 그린 뒤 합성해야 알파가 먹는다.
    decor = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(decor)
    cx, cy, r = 1224 * s, 8 * s, 316 * s
    ddraw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=DISC + (DISC_ALPHA,))
    gx, gy, gr = 1196 * s, 706 * s, 168 * s
    ddraw.ellipse([gx - gr, gy - gr, gx + gr, gy + gr], fill=GLOW + (14,))
    img = Image.alpha_composite(img, decor)

    draw = ImageDraw.Draw(img, "RGBA")

    # 좌측 상단 배지
    bx, by, bs, br = MARGIN_X * s, BADGE_Y * s, BADGE_SIZE * s, BADGE_RADIUS * s
    draw.rounded_rectangle([bx, by, bx + bs, by + bs], radius=br, fill=MINT + (255,))
    _badge_icon(draw, bx, by, bs, s)

    # 배지 옆 작은 글씨
    label = load_font(LABEL_SIZE * s, bold=False)
    if label is not None:
        draw.text((bx + bs + LABEL_GAP * s, by + bs / 2), LABEL_TEXT,
                  font=label, fill=LABEL_KOR + (255,), anchor="lm")

    # 메인 제목
    font, fitted = fit_title(title, TITLE_MAX_W * s, TITLE_AREA_H * s)
    if font is not None and fitted:
        lines, lh = fitted
        total = len(lines) * lh
        top = TITLE_AREA_TOP * s + (TITLE_AREA_H * s - total) / 2
        for idx, line in enumerate(lines):
            draw.text((MARGIN_X * s, top + idx * lh + lh / 2), line,
                      font=font, fill=TITLE_KOR + (255,), anchor="lm")

    # 하단 구분선 + 도메인
    draw.line([(MARGIN_X * s, RULE_Y * s), ((MARGIN_X + RULE_W) * s, RULE_Y * s)],
              fill=RULE_KOR + (150,), width=max(1, round(2.5 * s)))
    small = load_font(DOMAIN_SIZE * s, bold=False)
    if small is not None:
        draw.text((MARGIN_X * s, DOMAIN_Y * s), DOMAIN_TEXT,
                  font=small, fill=DOMAIN_KOR + (235,), anchor="la")

    return img.convert("RGB").resize((W, H), Image.LANCZOS)


# --------------------------------------------------------------------------
# 증분 생성
# --------------------------------------------------------------------------


def _load_manifest() -> dict:
    if not MANIFEST_PATH.exists():
        return {"version": DESIGN_VERSION, "entries": {}}
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"version": DESIGN_VERSION, "entries": {}}
    if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
        return {"version": DESIGN_VERSION, "entries": {}}
    return data


def _save_manifest(manifest: dict):
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")


def thumb_rel(slug: str) -> str:
    return "/static/img/thumbs/%s.png" % slug


def thumb_path(slug: str) -> Path:
    return THUMB_DIR / ("%s.png" % slug)


def generate_all(posts: list, force: bool = False):
    """발행 글 목록(dict: slug, title, draft)에 대해 썸네일을 (증분) 생성한다.

    반환: (만든 수, 건너뛴 수, 실패 수) 또는 Pillow 가 없으면 None.
    """
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("[thumb] 경고: Pillow 가 설치되어 있지 않아 썸네일을 건너뜁니다. "
              "(pip install pillow)", file=sys.stderr)
        return None

    if load_font(24) is None:
        print("[thumb] 경고: 한글 폰트를 찾지 못해 썸네일을 건너뜁니다.", file=sys.stderr)
        return None

    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    manifest = _load_manifest()
    if manifest.get("version") != DESIGN_VERSION:
        manifest = {"version": DESIGN_VERSION, "entries": {}}
    entries = manifest["entries"]

    made = skipped = failed = 0
    for post in posts:
        slug = str(post.get("slug") or "").strip()
        title = str(post.get("title") or "").strip()
        if not slug or not title or post.get("draft"):
            continue
        # frontmatter `thumb` 으로 직접 만든 대표 이미지가 있으면 자동 썸네일은 건너뛴다.
        custom = str((post.get("meta") or {}).get("thumb") or "").strip()
        if custom:
            skipped += 1
            continue
        path = thumb_path(slug)
        prev = entries.get(slug) or {}
        fresh = bool(prev.get("title") == title and path.exists()
                     and prev.get("version") == DESIGN_VERSION)
        if fresh and not force:
            skipped += 1
            continue
        try:
            image = render(title)
            image.save(path, "PNG", optimize=True)
            entries[slug] = {"title": title, "version": DESIGN_VERSION,
                             "file": path.name}
            made += 1
        except Exception as exc:  # 한 장 실패가 빌드를 멈추지 않게
            print("[thumb] 실패 %s: %s" % (slug, exc), file=sys.stderr)
            failed += 1

    # 사라진 글의 기록 정리
    live = {str(p.get("slug")) for p in posts if not p.get("draft")}
    for slug in list(entries):
        if slug not in live:
            entries.pop(slug, None)

    _save_manifest(manifest)
    return made, skipped, failed


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _read_frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    block = text[3:end] if end != -1 else ""
    meta = {}
    for line in block.splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line.strip())
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        meta[key] = value
    return meta


def collect_posts() -> list:
    posts = []
    if not POSTS_DIR.exists():
        return posts
    for path in sorted(POSTS_DIR.glob("*.md")):
        if path.name.startswith("_"):
            continue
        meta = _read_frontmatter(path)
        posts.append({
            "slug": meta.get("slug") or path.stem,
            "title": meta.get("title") or path.stem,
            "draft": str(meta.get("draft", "")).lower() in ("true", "yes"),
        })
    return posts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="머니플랜 글 썸네일 생성")
    parser.add_argument("--force", action="store_true", help="전체 재생성")
    args = parser.parse_args(argv)

    result = generate_all(collect_posts(), force=args.force)
    if result is None:
        return 1
    made, skipped, failed = result
    print("썸네일 %d개 생성, %d개 유지, %d개 실패 → %s"
          % (made, skipped, failed, THUMB_DIR.relative_to(ROOT)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
