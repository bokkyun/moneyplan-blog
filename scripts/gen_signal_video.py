#!/usr/bin/env python3
"""머니플랜 시그널 3.4초 차트 영상 생성기 (moneyplan.ai.kr 브랜드).

실제 일봉(OHLCV)과 실제 스캔 신호 날짜·건수로 1200x676 / 30fps / 3.4초 MP4를 만든다.
매일 자동 포스팅에서도 그대로 재사용할 수 있도록 모든 값은 CLI 인자로 받는다.

사용 예
-------
python3 scripts/gen_signal_video.py \
    --code 035720 --name 카카오 \
    --data work/035720_daily.json \
    --end 2026-12-11 \
    --signals '{"20261207":4,"20261208":1,"20261209":4,"20261210":3}' \
    --out static/img/posts/2026-12-12-kakao-q3-2026-ai-split-signal.mp4

데이터 파일을 주지 않으면 네이버 금융 일봉 API에서 직접 받아온다.
신호는 생략 가능하며(빈 값이면 마커 없이 가격 차트만), 날짜 키는 YYYYMMDD 또는 YYYY-MM-DD.

요구: Pillow, numpy(선택), ffmpeg. 한글 폰트는 scripts/fonts/NotoSansKR-*.ttf.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ── 고정 설정 ────────────────────────────────────────────────
W, H = 1200, 676   # yuv420p는 짝수 크기 필요
SS = 2                      # 슈퍼샘플링 배율
FPS = 30
ANIM_END = 3.0                 # 그래프·시그널·가격 애니메이션이 끝나는 시각
HOLD = 10.0                    # 완성 화면 정지 홀드(초)
SECONDS = ANIM_END + HOLD      # 13.0초 (총 길이)
N_FRAMES = int(round(SECONDS * FPS))   # 390

# 브랜드 색
BG = "#f7faf8"
BG_TOP = (251, 253, 252)
BG_BOT = (237, 245, 241)
DEEP = (42, 85, 74)         # #2a554a
MINT = (29, 158, 117)       # #1d9e75
MINT_D = (23, 132, 95)      # #17845f
TEXT = (25, 49, 38)         # #193126
MUTED = (95, 125, 111)      # #5f7d6f
SOFT = (140, 165, 153)
GRID = (223, 234, 228)
BAD = (204, 65, 65)         # #cc4141

# 차트 기하 (1x 좌표)
CL, CR = 116, 1128
CT, CB = 180, 536

# 타이밍 (초)
CHART_T0, CHART_T1 = 0.08, 1.78
PILL_T0, PILL_T1 = 1.88, 2.28
COUNT_T0, COUNT_T1 = 1.94, 2.44
PRICE_T0 = 2.56
FOOT_T0 = 2.60

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# ── 실행 중 채워지는 상태 ────────────────────────────────────
BARS: list = []
MAS: list = []
DATES: list = []
N = 0
XW = 0.0
TICKS: list = []
PLO = PHI = 0.0
SIGNALS: dict = {}
TOTAL = 0
MARK_T: list = []
LABEL_IDX: list = []
TITLE_END = 706
PILL_POS = "header"
NAME = ""
CODE = ""
SCAN_LABEL = ""
PRICE_LABEL = ""
PRICE_VALUE = 0
WEEK_TXT = ""
SOURCE_TXT = ""


# ── 렌더 도우미 ──────────────────────────────────────────────
_fc: dict = {}


def F(size, bold=True):
    key = (round(size * SS, 1), bold)
    if key not in _fc:
        path = BOLD if bold else REG
        _fc[key] = ImageFont.truetype(path, int(round(size * SS)))
    return _fc[key]


def px(v):
    return v * SS


def ease_out(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def ease_in_out(t):
    t = max(0.0, min(1.0, t))
    return 3 * t * t - 2 * t * t * t


def ease_back(t, s=1.9):
    t = max(0.0, min(1.0, t))
    return 1 + (s + 1) * (t - 1) ** 3 + s * (t - 1) ** 2


def rgba(c, a):
    return (c[0], c[1], c[2], max(0, min(255, int(round(a)))))


TXT_LAYER = None
TXT_DRAW = None


def text(d, xy, s, size, color, bold=True, anchor="la", ls=0.0, stroke=0, stroke_fill=None):
    f = F(size, bold)
    d = TXT_DRAW if TXT_DRAW is not None else d
    if ls == 0:
        d.text((px(xy[0]), px(xy[1])), s, font=f, fill=color, anchor=anchor,
               stroke_width=int(stroke * SS), stroke_fill=stroke_fill)
        return
    widths = [d.textlength(ch, font=f) / SS for ch in s]
    total = sum(widths) + ls * (len(s) - 1)
    x = xy[0]
    if anchor[0] == "m":
        x -= total / 2
    elif anchor[0] == "r":
        x -= total
    for ch, w in zip(s, widths):
        d.text((px(x), px(xy[1])), ch, font=f, fill=color, anchor="l" + anchor[1])
        x += w + ls
    return total


def tw(d, s, size, bold=True, ls=0.0):
    f = F(size, bold)
    return sum(d.textlength(ch, font=f) / SS for ch in s) + ls * (len(s) - 1)


def rrect(d, box, r, fill=None, outline=None, width=1):
    d.rounded_rectangle([px(box[0]), px(box[1]), px(box[2]), px(box[3])],
                        radius=px(r), fill=fill, outline=outline,
                        width=max(1, int(width * SS)))


def tri_up(d, cx, cy, w, h, fill):
    d.polygon([(px(cx), px(cy - h / 2)), (px(cx - w / 2), px(cy + h / 2)),
               (px(cx + w / 2), px(cy + h / 2))], fill=fill)


def X(i):
    return CL + (CR - CL) * i / (N - 1)


def Y(p):
    return CB - (p - PLO) / (PHI - PLO) * (CB - CT)


# ── 데이터 ───────────────────────────────────────────────────
def fetch_naver(code: str, start: str, end: str, timeout=20):
    """네이버 금융 일봉(시가/고가/저가/종가/거래량). start·end는 YYYY-MM-DD."""
    import urllib.request
    import urllib.parse

    q = urllib.parse.urlencode({
        "symbol": code, "requestType": "1", "timeframe": "day",
        "startTime": start.replace("-", ""), "endTime": end.replace("-", ""),
    })
    url = "https://api.finance.naver.com/siseJson.naver?" + q
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read().decode("utf-8", "replace")
    rows = []
    for m in re.finditer(r'\["(\d{8})",\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*(\d+)', text):
        rows.append({
            "date": m.group(1),
            "open": int(float(m.group(2))), "high": int(float(m.group(3))),
            "low": int(float(m.group(4))), "close": int(float(m.group(5))),
            "volume": int(m.group(6)),
        })
    rows.sort(key=lambda r: r["date"])
    return rows


def load_rows(path: str | None, code: str, end: str, window: int):
    if path:
        rows = json.load(open(path, encoding="utf-8"))
    else:
        end_d = dt.date.fromisoformat(end)
        start = (end_d - dt.timedelta(days=max(120, window * 6))).isoformat()
        rows = fetch_naver(code, start, end)
    rows.sort(key=lambda r: r["date"])
    return [r for r in rows if r["date"] <= end.replace("-", "")]


def nice_step(span: float, target=12) -> float:
    raw = max(1e-9, span / target)
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def fmt_date(d8: str) -> str:
    return "%s.%s.%s" % (d8[:4], d8[4:6], d8[6:8])


def short_date(d8: str) -> str:
    return "%s.%s" % (d8[4:6], d8[6:8])


def prepare(rows, signals, window, scan_label, ma_period):
    """전역 상태(차트·축·신호)를 채운다."""
    global BARS, MAS, DATES, N, XW, TICKS, PLO, PHI, SIGNALS, TOTAL, MARK_T, LABEL_IDX
    global SCAN_LABEL, PRICE_LABEL, PRICE_VALUE, WEEK_TXT, SOURCE_TXT

    if len(rows) < ma_period + 1:
        raise SystemExit("일봉 데이터가 부족합니다: %d행 (20일선 계산에 %d행 이상 필요)" % (len(rows), ma_period + 1))
    if len(rows) < window:
        raise SystemExit("일봉 데이터가 %d거래일보다 적습니다: %d행" % (window, len(rows)))

    closes = [r["close"] for r in rows]
    ma = []
    for i in range(len(rows)):
        if i >= ma_period - 1:
            ma.append(sum(closes[i - ma_period + 1:i + 1]) / ma_period)
        else:
            ma.append(None)

    BARS = rows[-window:]
    MAS = ma[-window:]
    DATES = [b["date"] for b in BARS]
    N = len(BARS)
    XW = (CR - CL) / (N - 1)

    pmin = min(b["low"] for b in BARS)
    pmax = max(b["high"] for b in BARS)
    pad = (pmax - pmin) * 0.10
    PLO, PHI = pmin - pad * 0.45, pmax + pad

    step = nice_step(PHI - PLO)
    TICKS = []
    v = math.floor(PLO / step) * step
    while v <= PHI + step:
        TICKS.append(int(v) if float(v).is_integer() else v)
        v += step

    # 신호: 25거래일 창 안에 있는 날짜만
    sig = {}
    for k, cnt in (signals or {}).items():
        d8 = str(k).replace("-", "")
        if not re.fullmatch(r"\d{8}", d8):
            raise SystemExit("신호 날짜 형식 오류: %r" % k)
        if cnt:
            sig[d8] = int(cnt)
    SIGNALS = {d: c for d, c in sig.items() if d in DATES}
    TOTAL = sum(SIGNALS.values())
    n_sig = sum(1 for d in DATES if d in SIGNALS)
    MARK_T = [min(2.20, 1.78 + 0.11 * j) for j in range(n_sig)]

    # x축 날짜 눈금: 2거래일 간격으로 촘촘히 + 시그널 발생일·마지막 종가일은 반드시
    # 글자가 겹치면 일반 눈금만 뒤에서부터 제거한다.
    must = {N - 1} | {i for i, dd in enumerate(DATES) if dd in SIGNALS}
    cand = sorted(set(range(0, N, 2)) | must)
    font_sz = 12.0
    font = F(font_sz, False)

    def _lab(i):
        dd = DATES[i]
        return "%d/%s" % (int(dd[4:6]), dd[6:])

    def _lw(i):
        return font.getlength(_lab(i)) / SS

    picked = []
    for i in cand:
        half = _lw(i) / 2
        if i in must:
            picked.append(i)
            continue
        x = X(i)
        if picked:
            j = picked[-1]
            if x - X(j) < _lw(j) / 2 + half + 6:
                continue
        picked.append(i)
    if 0 not in picked:
        picked.insert(0, 0)
    LABEL_IDX = picked

    # 스캔 라벨: 분석일까지의 최근 5거래일(스캐너가 훑는 구간)
    if scan_label:
        SCAN_LABEL = scan_label
    elif N >= 5:
        SCAN_LABEL = "%s ~ %s 스캔" % (fmt_date(DATES[-5]), short_date(DATES[-1]))
    else:
        SCAN_LABEL = "%s ~ %s 일봉" % (short_date(DATES[0]), short_date(DATES[-1]))

    last = BARS[-1]
    PRICE_LABEL = "%d월 %d일 종가" % (int(last["date"][4:6]), int(last["date"][6:]))
    PRICE_VALUE = last["close"]

    # 주간(최근 5거래일) 대비 — 표시 구간의 첫 종가에서 마지막 종가까지
    if len(rows) >= 5:
        base = rows[-5]["close"]
        diff = last["close"] - base
        pct = diff / base * 100
        sig_txt = "+" if diff > 0 else ("−" if diff < 0 else "")
        WEEK_TXT = "주간 %s → %s (%s%.1f%%)" % (f"{base:,}", f"{last['close']:,}", sig_txt, abs(pct))
    else:
        WEEK_TXT = ""

    SOURCE_TXT = "자료: KRX 일봉 %d거래일 · %s 종가" % (N, fmt_date(last["date"]))


# ── 배경 (한 번만) ───────────────────────────────────────────
def make_bg():
    h, w = H * SS, W * SS
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    top = np.array(BG_TOP, dtype=np.float32)
    bot = np.array(BG_BOT, dtype=np.float32)
    arr = top[None, None, :] * (1 - ys[..., None]) + bot[None, None, :] * ys[..., None]
    arr = np.repeat(arr, w, axis=1).astype(np.uint8)
    img = Image.fromarray(arr, "RGB")

    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov, "RGBA")
    od.ellipse([px(1120 - 330), px(-190), px(1120 + 330), px(440)], fill=(29, 158, 117, 10))
    od.ellipse([px(1120 - 210), px(-110), px(1120 + 210), px(310)], fill=(29, 158, 117, 8))
    od.ellipse([px(-260), px(430), px(300), px(980)], fill=(42, 85, 74, 7))
    img.paste(ov, (0, 0), ov)
    return img


BG_IMG = {}
DEBUG_F = False


# ── 영역 채우기 (민트 그라데이션) ────────────────────────────
def fill_area(img, pts):
    if len(pts) < 2:
        return
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).polygon([(px(x), px(y)) for x, y in pts], fill=255)
    m = np.asarray(mask, dtype=np.float32) / 255.0
    h, w = m.shape
    rows = np.arange(h, dtype=np.float32)
    y0, y1 = px(CT) * 0.75, px(CB)
    rel = np.clip((rows - y0) / max(1.0, (y1 - y0)), 0, 1)[:, None]
    a = (1 - rel) ** 1.15 * 62.0
    overlay = np.zeros((h, w, 4), dtype=np.uint8)
    overlay[..., 0] = MINT[0]
    overlay[..., 1] = MINT[1]
    overlay[..., 2] = MINT[2]
    overlay[..., 3] = (m * a).astype(np.uint8)
    ov = Image.fromarray(overlay, "RGBA")
    img.paste(ov, (0, 0), ov)


def partial_points(u):
    if u < 0:
        return []
    i = int(math.floor(u))
    f = u - i
    pts = [(X(k), Y(BARS[k]["close"])) for k in range(0, min(i, N - 1) + 1)]
    if i < N - 1:
        x = X(i) + (X(i + 1) - X(i)) * f
        y = Y(BARS[i]["close"]) + (Y(BARS[i + 1]["close"]) - Y(BARS[i]["close"])) * f
        pts.append((x, y))
    return pts


def partial_ma(u):
    if u < 0:
        return []
    i = int(math.floor(u))
    f = u - i
    pts = []
    for k in range(0, min(i, N - 1) + 1):
        if MAS[k] is not None:
            pts.append((X(k), Y(MAS[k])))
    if i < N - 1 and MAS[i] is not None and MAS[i + 1] is not None:
        x = X(i) + (X(i + 1) - X(i)) * f
        y = Y(MAS[i]) + (Y(MAS[i + 1]) - Y(MAS[i])) * f
        pts.append((x, y))
    return pts


# ── 헤더 ─────────────────────────────────────────────────────
def draw_header(img, d, t):
    global TITLE_END
    a = ease_out((t - 0.02) / 0.42)
    if a <= 0:
        return
    text(d, (72, 34), "머니플랜 시그널", 15, rgba(MINT_D, 235 * a), True, ls=0.6)
    lx = 72 + tw(d, "머니플랜 시그널", 15, True, 0.6) + 10
    d.ellipse([px(lx), px(41), px(lx + 4), px(45)], fill=rgba(MINT, 200 * a))
    text(d, (lx + 10, 34), SCAN_LABEL, 15, rgba(MUTED, 220 * a), False, ls=0.2)

    yt = 60 - 6 * (1 - a)
    # 제목이 오른쪽 가격 패널을 침범하지 않도록 필요하면 글자를 줄인다
    avail = 620
    size = 34
    code_size = 22
    tail = "· 매수 시그널"
    while size > 20:
        w = (tw(d, NAME, size, True, -0.3) + 10 +
             tw(d, "(%s)" % CODE, code_size, True) + 10 +
             tw(d, tail, size, True, -0.3))
        if w <= avail:
            break
        size -= 2
        code_size = max(17, code_size - 1)
    ynudge = (34 - size) * 0.55

    text(d, (72, yt + ynudge), NAME, size, rgba(DEEP, 255 * a), True, ls=-0.3)
    w1 = tw(d, NAME, size, True, -0.3)
    text(d, (72 + w1 + 10, yt + 6 + ynudge), "(%s)" % CODE, code_size, rgba(MUTED, 230 * a), True)
    w2 = tw(d, "(%s)" % CODE, code_size, True)
    text(d, (72 + w1 + 20 + w2, yt + ynudge), tail, size, rgba(TEXT, 255 * a), True, ls=-0.3)
    TITLE_END = 72 + w1 + 20 + w2 + tw(d, tail, size, True, -0.3)


def draw_price(img, d, t):
    a = ease_out((t - PRICE_T0) / 0.34)
    if a <= 0:
        return
    dy = 10 * (1 - a)
    text(d, (1130, 34 + dy), PRICE_LABEL, 14.5, rgba(MUTED, 225 * a), False, anchor="ra", ls=0.2)
    won_w = tw(d, "원", 20, True)
    text(d, (1130, 104 + dy), "원", 20, rgba(DEEP, 230 * a), True, anchor="rs")
    text(d, (1130 - won_w - 5, 104 + dy), f"{PRICE_VALUE:,}", 44, rgba(DEEP, 255 * a), True, anchor="rs", ls=-0.5)
    if WEEK_TXT:
        text(d, (1130, 128 + dy), WEEK_TXT, 13.5, rgba(MUTED, 220 * a), False, anchor="ra")


def draw_legend(img, d, t):
    a = ease_out((t - 0.30) / 0.45)
    if a <= 0:
        return
    ax = 72
    d.line([(px(ax), px(152)), (px(ax + 18), px(152))], fill=rgba(DEEP, 235 * a), width=int(3 * SS))
    text(d, (ax + 25, 143), "종가", 13.5, rgba(MUTED, 225 * a), False)
    x2 = ax + 25 + tw(d, "종가", 13.5, False) + 16
    d.line([(px(x2), px(152)), (px(x2 + 18), px(152))], fill=rgba(MINT, 235 * a), width=int(2.4 * SS))
    text(d, (x2 + 25, 143), "20일선", 13.5, rgba(MUTED, 225 * a), False)
    x3 = x2 + 25 + tw(d, "20일선", 13.5, False) + 16
    d.ellipse([px(x3 + 3), px(147.5), px(x3 + 12), px(156.5)], fill=rgba(MINT, 240 * a))
    text(d, (x3 + 19, 143), "시그널", 13.5, rgba(MUTED, 225 * a), False)


def draw_axes(img, d, t):
    a = ease_out((t - 0.05) / 0.5)
    if a <= 0:
        return
    for v in TICKS:
        y = Y(v)
        if y < CT - 4 or y > CB + 4:
            continue
        d.line([(px(CL), px(y)), (px(CR), px(y))], fill=rgba(GRID, 210 * a), width=max(1, int(1 * SS)))
        text(d, (CL - 14, y), f"{v:,}", 13, rgba(SOFT, 235 * a), False, anchor="rm")

    pp = ease_in_out((t - CHART_T0) / (CHART_T1 - CHART_T0))
    u = pp * (N - 1)
    for i in LABEL_IDX:
        dd = DATES[i]
        lab = f"{int(dd[4:6])}/{dd[6:]}"
        y = CB + 13
        fade = max(0.0, min(1.0, (u - i + 3) / 3))
        aa = a * fade
        if aa <= 0:
            continue
        d.line([(px(X(i)), px(CB + 2)), (px(X(i)), px(CB + 7))],
               fill=rgba(DEEP if i == N - 1 else SOFT, 150 * aa), width=max(1, int(1 * SS)))
        if i == N - 1:
            text(d, (X(i), y), lab, 12.5, rgba(DEEP, 245 * aa), True, anchor="ma")
        elif dd in SIGNALS:
            text(d, (X(i), y), lab, 12, rgba(MINT_D, 240 * aa), True, anchor="ma")
        else:
            text(d, (X(i), y), lab, 12, rgba(MUTED, 225 * aa), False, anchor="ma")


def draw_chart(img, d, t):
    u_raw = (t - CHART_T0) / (CHART_T1 - CHART_T0)
    if u_raw <= 0:
        return
    p = ease_in_out(u_raw)
    u = p * (N - 1)

    for i in range(N):
        if i > u:
            break
        b = BARS[i]
        up = b["close"] >= b["open"]
        col = (29, 158, 117) if up else (204, 65, 65)
        x = X(i)
        bw = XW * 0.32
        d.line([(px(x), px(Y(b["high"]))), (px(x), px(Y(b["low"])))], fill=rgba(col, 66), width=max(1, int(1 * SS)))
        top, bot = Y(max(b["open"], b["close"])), Y(min(b["open"], b["close"]))
        if bot - top < 1:
            bot = top + 1
        d.rectangle([px(x - bw / 2), px(top), px(x + bw / 2), px(bot)], fill=rgba(col, 58))

    mp = partial_ma(u)
    if len(mp) >= 2:
        d.line([(px(x), px(y)) for x, y in mp], fill=rgba(MINT, 225), width=int(2.4 * SS), joint="curve")

    cp = partial_points(u)
    if len(cp) >= 2 and cp[-1][0] - cp[0][0] > 14:
        area = cp + [(cp[-1][0], CB), (cp[0][0], CB)]
        fill_area(img, area)
        d.line([(px(x), px(y)) for x, y in cp], fill=rgba(MINT, 34), width=int(9 * SS), joint="curve")
        d.line([(px(x), px(y)) for x, y in cp], fill=rgba(DEEP, 255), width=int(4.2 * SS), joint="curve")
        ex, ey = cp[-1]
        if u >= N - 1.001:
            d.ellipse([px(ex - 5.5), px(ey - 5.5), px(ex + 5.5), px(ey + 5.5)],
                      fill=(255, 255, 255, 255), outline=rgba(DEEP, 255), width=int(3 * SS))


def draw_signals(img, d, t):
    idxs = [(i, DATES[i], SIGNALS[DATES[i]]) for i in range(N) if DATES[i] in SIGNALS]
    placed: list = []
    for k, (i, dd, cnt) in enumerate(idxs):
        t_in = MARK_T[k] if k < len(MARK_T) else 2.2
        if t < t_in:
            continue
        x = X(i)
        y = Y(BARS[i]["close"])
        age = t - t_in

        band = ease_out(age / 0.30)
        d.rectangle([px(x - XW * 0.40), px(CT), px(x + XW * 0.40), px(CB)],
                    fill=(29, 158, 117, int(15 * band)))

        for ring in range(2):
            rt = (age - ring * 0.16) / 0.62
            if 0 <= rt <= 1:
                r = 7 + 17 * ease_out(rt)
                al = 190 * (1 - rt) ** 1.5
                d.ellipse([px(x - r), px(y - r), px(x + r), px(y + r)],
                          outline=rgba(MINT, al), width=int(2.2 * SS))

        s = ease_back(age / 0.26)
        r = 7.2 * max(0.2, s)
        d.ellipse([px(x - r), px(y - r), px(x + r), px(y + r)],
                  fill=(255, 255, 255, 255), outline=rgba(MINT_D, 255), width=int(2.6 * SS))
        d.ellipse([px(x - r * 0.42), px(y - r * 0.42), px(x + r * 0.42), px(y + r * 0.42)],
                  fill=rgba(MINT, 255))

        la = ease_out((age - 0.10) / 0.28)
        if la > 0:
            ly = y - 32 - 5 * (1 - la)
            # 이웃 라벨과 겹치면 한 단 더 올린다
            for (pxp, pyp) in placed:
                if abs(pxp - x) < 40 and abs(pyp - ly) < 26:
                    ly = pyp - 26
            placed.append((x, ly))
            text(d, (x, ly), f"{cnt}건", 13, rgba(MINT_D, 250 * la), True, anchor="mb",
                 stroke=2.6, stroke_fill=rgba((247, 250, 248), 235 * la))


def draw_pill(img, d, t):
    if t < PILL_T0 or TOTAL <= 0:
        return
    pop = ease_back((t - PILL_T0) / (PILL_T1 - PILL_T0), 2.2)
    a = ease_out((t - PILL_T0) / 0.16)

    label_full = f"신호 {TOTAL}건"
    base_sz = 21
    w = tw(d, label_full, base_sz, True, 0.3) + 46
    hgt = 38
    if PILL_POS == "header":
        cx, cy = TITLE_END + 22 + w / 2, 88
    else:
        cx, cy = PILL_POS
    s = max(0.05, pop)
    ww, hh = w * s, hgt * s
    box = [cx - ww / 2, cy - hh / 2, cx + ww / 2, cy + hh / 2]

    rrect(d, [box[0], box[1] + 3, box[2], box[3] + 4], 19 * s, fill=(29, 158, 117, int(26 * a)))
    rrect(d, box, 19 * s, fill=rgba(MINT, 255 * a))

    cnt = int(round(TOTAL * ease_out((t - COUNT_T0) / (COUNT_T1 - COUNT_T0))))
    sz = base_sz * s
    tri_up(d, box[0] + 26 * s, cy, 13 * s, 12 * s, (255, 255, 255, int(255 * a)))
    text(d, (box[0] + 40 * s, cy), f"신호 {cnt}건", sz, (255, 255, 255, int(255 * a)), True,
         anchor="lm", ls=0.3 * s)


def draw_footer(img, d, t):
    a = ease_out((t - FOOT_T0) / 0.36)
    if a <= 0:
        return
    dy = 8 * (1 - a)
    d.line([(px(72), px(584 + dy)), (px(1128), px(584 + dy))], fill=rgba(GRID, 235 * a),
           width=max(1, int(1.2 * SS)))
    d.ellipse([px(72), px(600 + dy), px(80), px(608 + dy)], fill=rgba(MINT, 255 * a))
    text(d, (88, 598 + dy), "moneyplan.ai.kr", 19, rgba(DEEP, 250 * a), True, ls=0.1)
    text(d, (1130, 601 + dy), SOURCE_TXT, 13, rgba(MUTED, 225 * a), False, anchor="ra")
    text(d, (600, 601 + dy), "신호는 관심의 크기, 판단은 재무제표부터", 13,
         rgba(SOFT, 240 * a), False, anchor="ma")


# ── 프레임 ───────────────────────────────────────────────────
def render(fi):
    global TXT_LAYER, TXT_DRAW
    t = min(fi / FPS, ANIM_END)
    img = BG_IMG["img"].copy()
    d = ImageDraw.Draw(img, "RGBA")
    TXT_LAYER = Image.new("RGBA", img.size, (0, 0, 0, 0))
    TXT_DRAW = ImageDraw.Draw(TXT_LAYER, "RGBA")

    draw_axes(img, d, t)
    draw_chart(img, d, t)
    draw_signals(img, d, t)
    draw_legend(img, d, t)
    draw_header(img, d, t)
    draw_price(img, d, t)
    draw_pill(img, d, t)
    draw_footer(img, d, t)

    out = Image.alpha_composite(img.convert("RGBA"), TXT_LAYER).convert("RGB")
    TXT_LAYER = TXT_DRAW = None
    return out.resize((W, H), Image.LANCZOS)


def parse_signals(value):
    if not value:
        return {}
    if os.path.exists(value):
        return json.load(open(value, encoding="utf-8"))
    return json.loads(value)


def main(argv=None):
    global BOLD, REG, BG_IMG, NAME, CODE
    p = argparse.ArgumentParser(description="머니플랜 시그널 3.4초 차트 MP4 생성기")
    p.add_argument("--code", required=True, help="종목코드 (예: 035720)")
    p.add_argument("--name", required=True, help="종목명 (예: 카카오)")
    p.add_argument("--end", default=dt.date.today().isoformat(), help="기준일 YYYY-MM-DD (이날까지의 일봉)")
    p.add_argument("--signals", default="", help='날짜별 신호 건수 JSON 또는 파일 경로. 예: {"20261207":4,"20261208":1}')
    p.add_argument("--data", default="", help="일봉 JSON 파일(없으면 네이버 금융에서 조회)")
    p.add_argument("--out", required=True, help="출력 MP4 경로")
    p.add_argument("--window", type=int, default=25, help="표시할 거래일 수 (기본 25)")
    p.add_argument("--ma", type=int, default=20, help="이동평균 기간 (기본 20)")
    p.add_argument("--scan-label", default="", help='헤더 스캔 문구. 예: "2026.12.07 ~ 12.11 스캔"')
    p.add_argument("--font-dir", default=os.path.join(SCRIPT_DIR, "fonts"))
    p.add_argument("--crf", type=int, default=20)
    p.add_argument("--keep-frames", default="", help="프레임 PNG를 남길 폴더")
    args = p.parse_args(argv)

    BOLD = os.path.join(args.font_dir, "NotoSansKR-Bold.ttf")
    REG = os.path.join(args.font_dir, "NotoSansKR-Regular.ttf")
    NAME = args.name
    CODE = args.code
    for f in (BOLD, REG):
        if not os.path.exists(f):
            raise SystemExit("폰트가 없습니다: %s" % f)

    rows = load_rows(args.data or None, args.code, args.end, args.window)
    prepare(rows, parse_signals(args.signals), args.window, args.scan_label, args.ma)
    BG_IMG["img"] = make_bg()

    frames = args.keep_frames or tempfile.mkdtemp(prefix="signal_frames_")
    if args.keep_frames:
        shutil.rmtree(frames, ignore_errors=True)
    os.makedirs(frames, exist_ok=True)

    for fi in range(N_FRAMES):
        render(fi).save(os.path.join(frames, "f%04d.png" % fi))

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS),
           "-i", os.path.join(frames, "f%04d.png"),
           "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
           "-crf", str(args.crf), "-preset", "slow", "-movflags", "+faststart",
           "-r", str(FPS), args.out]
    subprocess.run(cmd, check=True)
    if not args.keep_frames:
        shutil.rmtree(frames, ignore_errors=True)

    size = os.path.getsize(args.out)
    print("saved %s (%.0f KB) · %s %s · 신호 %d건 (%s)" % (
        args.out, size / 1024, args.name, args.code, TOTAL,
        ", ".join("%s=%d" % (d, c) for d, c in sorted(SIGNALS.items())) or "없음"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
