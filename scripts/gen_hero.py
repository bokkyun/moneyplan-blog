"""글 상단 '지시봉 차트 컷'(1200x630) 생성기. LG생활건강우 히어로의 캐릭터·배경을 그대로 쓴다.
usage: python scripts/gen_hero.py [slug ...]   설정은 scripts/heroes.json
"""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
POSTS = ROOT / "static/img/posts"
BASE = POSTS / "2026-12-28-lg-hnh-preferred-2026-turnaround-low-pbr-hero.png"
W, H = 1200, 630
INK, GREY, BLUE, RED, GREEN = "#1d1a17", "#6b665e", "#2b62c4", "#d8332f", "#1b7a45"
YEL, BOX = "#fbc52d", "#ffe98f"
AX, TOP, BOT, RIGHT = 319, 130, 572, 1168


def font(size, bold=True):
    return ImageFont.truetype(str(ROOT / f"scripts/fonts/NotoSansKR-{'Bold' if bold else 'Regular'}.ttf"), size)


def canvas():
    """캐릭터(왼쪽)만 남기고 나머지는 같은 종이 배경으로 채운다."""
    a = np.asarray(Image.open(BASE).convert("RGB")).astype(float)
    yy, xx = np.mgrid[0:H, 0:W]
    u, v = xx / W, yy / H
    bg = (a.min(2) > 215) & (a.max(2) - a.min(2) < 18)
    X = np.stack([np.ones_like(u), u, v, u * u, v * v, u * v], -1)
    m = bg & ((xx + yy) % 7 == 0)
    coef, *_ = np.linalg.lstsq(X[m], a[m], rcond=None)
    paper = X @ coef + np.random.default_rng(3).normal(0, 1.1, (H, W, 1))
    keep = np.clip((219 - xx) / 5, 0, 1) * np.clip((yy - 62) / 6, 0, 1)
    out = a * keep[..., None] + paper * (1 - keep[..., None])
    return Image.fromarray(np.clip(out, 0, 255).astype("uint8"))


def pill(d, x, cy, text, fill, ink, size=28, anchor="l"):
    f = font(size); w = d.textlength(text, font=f) + 34; h = size + 18
    x0 = x if anchor == "l" else x - w
    d.rounded_rectangle((x0 + 4, cy - h / 2 + 5, x0 + w + 4, cy + h / 2 + 5), 15, fill="#ddd6c4")
    d.rounded_rectangle((x0, cy - h / 2, x0 + w, cy + h / 2), 15, fill=fill, outline=INK, width=4)
    d.text((x0 + w / 2, cy - 1), text, font=f, fill=ink, anchor="mm")
    return x0, x0 + w


def dashed(d, y, color, width, x1=RIGHT):
    x = AX
    while x < x1:
        d.line((x, y, min(x + 24, x1), y), fill=color, width=width); x += 40


def draw(c, out):
    im = canvas(); d = ImageDraw.Draw(im)
    vals = [c["price"], c["breakout"], c["lo"], c["hi"], c["stop"]]
    span = max(vals) - min(vals)
    step = next(s for s in (50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000) if span / s <= 6)
    lo, hi = min(vals) - span * .10, max(vals) + span * .13
    y = lambda v: BOT - (v - lo) / (hi - lo) * (BOT - TOP)
    pill(d, 22, 32, c["badge"], YEL, INK, 25)
    d.text((228, 87), f'{c["name"]} ({c["code"]})', font=font(42), fill=INK, anchor="lm")
    d.text((1178, 88), c["fact"], font=font(28), fill=GREEN, anchor="rm")
    d.text((1178, 33), "머니캘", font=font(26, False), fill=GREY, anchor="rm")
    d.line((AX, TOP - 6, AX, BOT + 6), fill=INK, width=4)
    t = int(-(-lo // step) * step)
    while t <= hi:
        d.line((AX - 13, y(t), AX, y(t)), fill=INK, width=4)
        d.text((AX - 19, y(t) - 1), f"{t:,}", font=font(25, False), fill=GREY, anchor="rm"); t += step
    # 구간 상자
    a, b = y(c["hi"]), y(c["lo"]); inside = c["lo"] <= c["price"] <= c["hi"]
    d.rounded_rectangle((358, a + 5, RIGHT + 5, b + 6), 16, fill="#ddd6c4")
    d.rounded_rectangle((353, a, RIGHT, b), 16, fill=BOX, outline=INK, width=5)
    h = b - a; s2 = int(min(45 if inside else 60, h * .46)); s1 = int(min(36, h * .29)); cx = 600 if inside else 760
    if h >= 100:
        d.text((cx, a + h * .30), c["zone"], font=font(s1), fill=INK, anchor="mm")
        d.text((cx, a + h * .68), f'{c["lo"]:,} ~ {c["hi"]:,}원', font=font(s2), fill=BLUE, anchor="mm")
    else:
        raise SystemExit(f'{c["name"]}: 구간 상자가 너무 얇음 {h:.0f}px')
    # 돌파선
    by, py = y(c["breakout"]), y(c["price"])
    dashed(d, by, "#857d70", 5)
    ly = by - 24 if (py > by or by - py > 74) else by + 24
    d.text((AX + 14, ly), f'{c["bword"]} {c["breakout"]:,}원', font=font(27), fill=GREY, anchor="lm")
    # 손절선
    dashed(d, y(c["stop"]), RED, 7, 940)
    pill(d, RIGHT, y(c["stop"]), f'{c["sword"]} {c["stop"]:,}원', RED, "white", 27, "r")
    # 현재가
    ptxt = f'{c["day"]} {c["price"]:,}원'
    if inside:
        pill(d, RIGHT - 22, py, ptxt, "#2f2a25", "white", 27, "r")
    else:
        d.line((AX, py, RIGHT, py), fill=INK, width=4)
        pill(d, AX + 12, py - 26, ptxt, "#2f2a25", "white", 28)
        pill(d, RIGHT, py - 26, f'구간 위 +{(c["price"] / c["hi"] - 1) * 100:.1f}%', YEL, INK, 26, "r")
    d.text((AX + 14, 608), c["note"] + " · 투자 권유 아님", font=font(20, False), fill=GREY, anchor="lm")
    im.save(out, optimize=True); print(out.name)


if __name__ == "__main__":
    cfg = json.loads((ROOT / "scripts/heroes.json").read_text(encoding="utf8"))
    for k, c in cfg.items():
        if len(sys.argv) < 2 or k in sys.argv[1:]:
            draw(c, POSTS / f"{k}-hero.png")
