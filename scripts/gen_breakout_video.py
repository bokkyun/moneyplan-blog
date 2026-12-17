#!/usr/bin/env python3
"""2단 지표 돌파/시그널 애니메이션 생성기 (moneyplan.ai.kr 브랜드)

네이버 금융 일봉(180거래일 이상)을 자동 조회해 EMA12/EMA26 → MACD, Signal(EMA9),
SMA20을 계산하고 최근 25거래일을 2단 차트(상단 주가+20일선 / 하단 MACD+Signal)로 그린다.

- 최근 25거래일 안에 20일선 상향 돌파 / MACD 골든크로스가 있으면 교차 좌표에
  3겹 펄스 링 + 수치 배지를 강조한다. (패널마다 가장 최근 돌파 1건)
- 돌파가 없는 종목은 실패하지 않고 2단 차트를 그대로 그리며, --signals 로 넘긴
  실제 스캔 시그널 발생일(최근 시그널)에 마커·배지를 띄우는 폴백으로 동작한다.
- 마무리 클로즈업: 애니메이션이 끝나면 전체 화면을 3초 정지 홀드한 뒤, 0.6초 동안
  차트 위에 어두운 민트 틴트를 깔고 화면 정중앙에 큼직한 고해상도 클로즈업 카드를
  띄워 마지막 6초를 보여 준다(SS=2로 직접 렌더링해 글씨가 선명하다).
  카드에는 신호 목록 모드면 종목명·최근 매수 신호 N건·기간과 ①~⑭ 신호를 큰 글씨로,
  일반 모드면 돌파 이벤트(20일선 상향 돌파·MACD 골든크로스) 카드를 모아 보여 준다.
- 스펙: 1200×676, 30fps, H.264(yuv420p + faststart), scripts/fonts/NotoSansKR-Bold.ttf.

사용 예:
  python3 scripts/gen_breakout_video.py --code 006650 --name 대한유화 --end 2026-12-08 \
      --signals data/scan-signals/006650.json --out static/img/posts/xx-signal.mp4
  python3 scripts/gen_breakout_video.py --code 005930 --name 삼성전자 --end 2026-12-11 --stills

--signals 형식(JSON 문자열 또는 JSON 파일 경로):
  ["2026-12-09", "2026-12-03"]
  {"2026-12-09": "MACD 골든크로스, 20일선 돌파"}
  [{"date": "2026-12-09", "label": "MACD 골든크로스"}, ...]

--signal-list 는 여러 건(예: 한 주 8건)의 스캔 신호를 날짜 순서대로 하나씩
점등하는 모드다. 차트 폭을 줄이고 오른쪽에 신호 목록 패널을 두며, 각 신호는
차트 위 ①~⑧ 번호 마커로 켜지고 같은 날 신호는 세로로 쌓아 겹치지 않게 한다.
애니메이션(마지막 점등 + 0.9초) 뒤 3초 전체 홀드 → 0.6초 전환 → 마지막 6초는
화면 중앙 클로즈업 카드로 신호 목록을 크게 보여 준다.
  [{"date": "2026-12-09", "name": "20일선 돌파"}, ...]
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ── 기본 설정 ────────────────────────────────────────────────
W, H = 1200, 676
SS = 2                      # 슈퍼샘플링 배율
FPS = 30
# 신호 목록 모드(--signal-list) 타이밍
SIG_T0 = 3.20               # 첫 신호 점등 시각
SIG_STEP = 0.40             # 신호 사이 간격
SIG_TAIL = 0.90             # 마지막 점등 뒤 여운

# 마무리 클로즈업 타이밍
HOLD_FULL = 3.0             # 전체 화면 정지 홀드 (애니메이션 직후)
ZOOM_DUR = 0.6              # 줌인 전환 길이
CLOSE_HOLD = 6.0            # 클로즈업 정지 길이 (사용자 요청: 마지막 6초)
# 클로즈업 카드
CARD_W = 980.0              # 카드 가로 (논리 px)
CARD_MAX_H = 560.0          # 카드 세로 최대
CARD_PAD = 44.0             # 그림자용 여백
TINT_RGB = (18, 36, 29)     # 배경 차트를 은은하게 가리는 딥그린 틴트
TINT_MAX = 175.0            # 틴트 최대 알파

WIN = 25                    # 최근 25거래일 구간
HIST = 180                  # 최소 조회 거래일

ROOT = Path(__file__).resolve().parent.parent          # moneyplan-blog/
FONT_DIR = ROOT / "scripts" / "fonts"
BOLD = FONT_DIR / "NotoSansKR-Bold.ttf"
REG = FONT_DIR / "NotoSansKR-Regular.ttf"
CACHE_DIR = Path("/workspace/work/ohlcv_cache")

# 브랜드 색
BG_TOP = (251, 253, 252)
BG_BOT = (236, 244, 240)
DEEP = (42, 85, 74)          # #2a554a
MINT = (29, 158, 117)        # #1d9e75
MINT_D = (22, 128, 92)
TEXT = (25, 49, 38)
MUTED = (95, 125, 111)
SOFT = (142, 167, 155)
GRID = (222, 233, 227)
GOLD = (208, 138, 44)        # 20일선 (앰버 점선)
ACCENT = (224, 90, 43)       # #e05a2b 돌파 강조
NEG = (214, 116, 92)         # 음수 히스토그램


# ── 데이터 ───────────────────────────────────────────────────
def norm_date(s: str) -> str:
    s = str(s).strip().replace("-", "").replace(".", "").replace("/", "")
    if not re.fullmatch(r"\d{8}", s):
        raise ValueError(f"날짜 형식이 아닙니다: {s!r}")
    return s


def fetch_daily(code: str, end: str, cache_dir: Path = CACHE_DIR) -> list[dict]:
    """네이버 금융 일봉. end(YYYYMMDD)까지 1년치를 받아 180거래일 이상 확보한다."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / f"{code}_{end}.json"
    if cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if len(data) >= HIST and data[-1]["date"] <= end:
                return data
        except Exception:
            pass

    start = f"{int(end[:4]) - 1}{end[4:]}"
    params = {
        "symbol": code, "requestType": "1", "startTime": start,
        "endTime": end, "timeframe": "day",
    }
    query = "&".join(f"{k}={v}" for k, v in params.items())
    url = "https://api.finance.naver.com/siseJson.naver?" + query
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        text = r.read().decode("utf-8", "replace")

    rows = []
    for m in re.finditer(
        r'\["(\d{8})",\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*(\d+)', text
    ):
        d = m.group(1)
        if d > end:
            continue
        rows.append({
            "date": d, "open": int(float(m.group(2))), "high": int(float(m.group(3))),
            "low": int(float(m.group(4))), "close": int(float(m.group(5))),
            "volume": int(m.group(6)),
        })
    rows.sort(key=lambda r: r["date"])
    if len(rows) < HIST:
        raise SystemExit(f"{code}: 일봉 {len(rows)}건뿐입니다 (최소 {HIST}거래일 필요)")
    cache.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def load_signals(spec: str | None) -> dict[str, list[str]]:
    """--signals 입력을 {YYYYMMDD: [라벨,...]} 로 정규화한다."""
    if not spec:
        return {}
    txt = spec
    p = Path(spec)
    if p.exists():
        txt = p.read_text(encoding="utf-8")
    data = json.loads(txt)
    out: dict[str, list[str]] = {}

    def add(date, label):
        d = norm_date(date)
        label = (label or "").strip()
        out.setdefault(d, [])
        if label and label not in out[d]:
            out[d].append(label)

    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (list, tuple)):
                for lab in v:
                    add(k, lab)
            else:
                add(k, v)
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, str):
                add(item, "")
            elif isinstance(item, dict):
                add(item.get("date") or item.get("d") or "",
                    item.get("label") or item.get("name") or item.get("signal") or "")
    return out


# ── 지표 ─────────────────────────────────────────────────────
def ema(vals, period):
    k = 2.0 / (period + 1)
    out, e = [], None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k)
        out.append(e)
    return out


def sma(vals, period):
    out = [None] * len(vals)
    run = 0.0
    for i, v in enumerate(vals):
        run += v
        if i >= period:
            run -= vals[i - period]
        if i >= period - 1:
            out[i] = run / period
    return out


def find_crosses(a, b, upward=True):
    """a가 b를 상향 돌파하는 지점들 -> [(앞 인덱스, frac, 인덱스), ...]"""
    res = []
    for i in range(1, len(a)):
        if a[i - 1] is None or b[i - 1] is None or a[i] is None or b[i] is None:
            continue
        d0, d1 = a[i - 1] - b[i - 1], a[i] - b[i]
        if upward and d0 < 0 <= d1:
            res.append((i - 1, -d0 / (d1 - d0) if d1 != d0 else 0.0, i))
        elif not upward and d0 >= 0 > d1:
            res.append((i - 1, -d0 / (d1 - d0) if d1 != d0 else 0.0, i))
    return res


# ── 렌더 도우미 ──────────────────────────────────────────────
def clamp01(t):
    return max(0.0, min(1.0, t))


def ease_out(t):
    t = clamp01(t)
    return 1 - (1 - t) ** 3


def ease_in_out(t):
    t = clamp01(t)
    return 3 * t * t - 2 * t * t * t


def ease_back(t, s=1.9):
    t = clamp01(t)
    return 1 + (s + 1) * (t - 1) ** 3 + s * (t - 1) ** 2


def rgba(c, a):
    return (c[0], c[1], c[2], int(max(0, min(255, round(a)))))


def fmt_date(d):
    return f"{d[4:6]}/{d[6:]}"


def nice_ticks(lo, hi, steps):
    best = None
    for st in steps:
        t0 = math.ceil(lo / st) * st
        ticks, v = [], t0
        while v <= hi + 1e-9:
            ticks.append(round(v, 6))
            v += st
        if 3 <= len(ticks) <= 6:
            if len(ticks) <= 5:
                return ticks
            best = best or ticks
    if best:
        return best
    t0 = math.ceil(lo / steps[-1]) * steps[-1]
    ticks, v = [], t0
    while v <= hi + 1e-9:
        ticks.append(round(v, 6))
        v += steps[-1]
    return ticks


PRICE_STEPS = [10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000,
               10000, 20000, 25000, 50000, 100000, 200000, 250000, 500000, 1000000]
MACD_STEPS = [0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000,
              2000, 2500, 5000, 10000, 20000, 25000, 50000]


# ── 영상 한 편 ───────────────────────────────────────────────
class BreakoutVideo:
    def __init__(self, code, name, end, signals=None, rows=None, font_bold=BOLD, font_reg=REG,
                 signal_items=None, sig_title=None, sig_sub=None):
        self.code = code
        self.name = name
        self.sig_title = sig_title or "최근 매수 신호"
        self.end = norm_date(end)
        self.font_bold = str(font_bold)
        self.font_reg = str(font_reg)
        self.sig_map = load_signals(signals)
        self.sig_items = []
        for it in (signal_items or []):
            d = norm_date(it.get("date") or it.get("d") or "")
            nm = (it.get("name") or it.get("label") or "").strip()
            self.sig_items.append({"d": d, "name": nm})
        # 신호 목록 부제는 넘겨받은 신호의 실제 기간으로 만든다(고정 문구가 남지 않게).
        if sig_sub:
            self.sig_sub = sig_sub
        elif self.sig_items:
            first, last = self.sig_items[0]["d"], self.sig_items[-1]["d"]
            self.sig_sub = f"{int(first[4:6])}/{int(first[6:])} ~ {int(last[4:6])}/{int(last[6:])} · KIS 스캔"
        else:
            self.sig_sub = ""


        self.rows = rows or fetch_daily(code, self.end)
        self.rows = [r for r in self.rows if r["date"] <= self.end]
        self.all_dates = [r["date"] for r in self.rows]
        closes_all = [r["close"] for r in self.rows]
        e12 = ema(closes_all, 12)
        e26 = ema(closes_all, 26)
        macd_all = [a - b for a, b in zip(e12, e26)]
        sig_all = ema(macd_all, 9)
        ma_all = sma(closes_all, 20)

        self.n = len(self.rows)
        self.off = self.n - WIN
        bars = self.rows[self.off:]
        self.bars = bars
        self.dates = [b["date"] for b in bars]
        self.closes = [b["close"] for b in bars]
        self.ma = [ma_all[self.off + i] for i in range(WIN)]
        self.macd = [macd_all[self.off + i] for i in range(WIN)]
        self.sig = [sig_all[self.off + i] for i in range(WIN)]
        self.hist = [m - s for m, s in zip(self.macd, self.sig)]
        self.NPTS = WIN

        # 좌표계 (신호 목록 모드에서는 오른쪽에 패널을 두느라 차트 폭을 줄인다)
        self.CL, self.CR = 112, (852 if self.sig_items else 1128)
        self.RPAD = 54
        self.P1_T, self.P1_B = 158, 400
        self.P2_T, self.P2_B = 436, 590

        p_lo = min(min(b["low"] for b in bars), min(x for x in self.ma if x is not None))
        p_hi = max(max(b["high"] for b in bars), max(x for x in self.ma if x is not None))
        pad = (p_hi - p_lo) * 0.10
        self.P_LO, self.P_HI = p_lo - pad * 0.55, p_hi + pad * 0.75

        mvals = self.macd + self.sig + [0.0]
        m_lo, m_hi = min(mvals), max(mvals)
        mpad = (m_hi - m_lo) * 0.14
        self.M_LO, self.M_HI = m_lo - mpad, m_hi + (m_hi - m_lo) * 0.42

        self.P_TICKS = nice_ticks(self.P_LO, self.P_HI, PRICE_STEPS)
        self.M_TICKS = nice_ticks(self.M_LO, self.M_HI, MACD_STEPS)
        self.M_DEC = max(abs(v) for v in self.M_TICKS) < 100

        # 이벤트
        self.events = self._find_events()
        if self.sig_items:
            # 스캔 신호는 패널이 설명하므로 폴백 시그널 이벤트를 만들지 않고,
            # 과거 날짜에 발생한 지표 교차도 표시하지 않는다(오늘 신호만 남긴다).
            today = self.sig_items[-1]["d"]
            self.events = [e for e in self.events
                           if e["kind"] in ("ma", "macd") and e["date"] == today]

        # 애니메이션 타이밍
        self.T_AXIS = 0.30
        self.T_DRAW0, self.T_DRAW1 = 0.18, 3.20
        idxs = [e["idx"] for e in self.events]
        self.UB = float(max(idxs)) if idxs else float(self.NPTS - 1)
        # 돌파/시그널이 마지막 봉이면 꼬리가 없으므로 조금 일찍 그려 두고 펄스를 보여 준다
        if self.UB >= self.NPTS - 2:
            self.T_B, self.T_DRAW1 = 2.45, 2.78
        else:
            self.T_B = 2.55
        self._schedule()

        if self.sig_items:
            # 신호 8건을 먼저 다 그려 두고, 목록 패널과 번호 마커를 순서대로 켠다
            self.T_B, self.T_DRAW1 = 1.95, 2.45
            self._schedule()
            last_light = SIG_T0 + (len(self.sig_items) - 1) * SIG_STEP + SIG_TAIL
        else:
            last_light = max(self.T_DRAW1, self.reveal_max) + 0.45
        # 애니메이션 → 3초 전체 홀드 → 0.6초 줌인 → 마지막 6초 클로즈업
        self.ANIM_END = last_light
        self.ZOOM_AT = self.ANIM_END + HOLD_FULL
        self.ZOOM_END = self.ZOOM_AT + ZOOM_DUR
        self.DUR = self.ZOOM_END + CLOSE_HOLD
        self.NF = int(round(self.DUR * FPS))
        self._build_chip_layout()

        # 배경/점유맵/폰트
        self._fc = {}
        self.occ = self._build_occ()
        self.bg_base = self._make_bg()
        self.bg = self.bg_base.copy()
        self.txt_layer = Image.new("RGBA", self.bg.size, (0, 0, 0, 0))
        self.txt_draw = ImageDraw.Draw(self.txt_layer, "RGBA")
        # 마지막 6초 클로즈업 카드(고해상도 SS 배율로 미리 렌더링)
        self.card = None
        self.card_w = 0.0
        self.card_h = 0.0
        self.card_face = (0.0, 0.0)
        self._closeup_base = None
        self._closeup_final = None
        self._hold_frame = None
        self._build_closeup_card()

        # x축 눈금: 2거래일 간격 + 이벤트일 + 마지막일 (신호일은 패널·마커가 알려 주므로 생략)
        ev_idx = {e["idx"] for e in self.events}
        self.strong_idx = ev_idx
        idxs = sorted({i for i in range(0, self.NPTS, 2)} | self.strong_idx | {self.NPTS - 1})
        idxs = [i for i in idxs
                if i in self.strong_idx or i == self.NPTS - 1
                or all(abs(self.X(i) - self.X(j)) > 52 for j in self.strong_idx)]
        self.XL_IDX = idxs

        self.cross_types = sorted({e["kind"] for e in self.events if e["kind"] in ("ma", "macd")})
        self.has_signal_event = any(e["kind"] == "signal" for e in self.events)

    # ── 신호 마커 배치 ──
    def sig_time(self, i):
        return SIG_T0 + i * SIG_STEP

    def _build_chip_layout(self):
        """신호 마커(번호 원) 자리. 같은 날 신호는 그날 종가 위로 세로로 쌓는다."""
        self.chip_pos = [None] * len(self.sig_items)
        self.chip_anchor = {}
        self.chip_r = 10.2 if len(self.sig_items) <= 8 else 8.6
        dts = []
        for it in self.sig_items:
            if it["d"] not in dts:
                dts.append(it["d"])
        ncol = max(1, len(dts))
        spacing = 16.0 if ncol <= 2 else 26.0
        for g, dt in enumerate(dts):
            if dt not in self.dates:
                continue
            idx = self.dates.index(dt)
            cx = self.X(idx) + (g - (ncol - 1) / 2.0) * spacing
            # 날짜 열이 많으면 가운데 정렬 오프셋이 커져 마커가 오른쪽 신호 패널을 침범한다
            cx = min(max(cx, self.CL + 8.0), self.CR - 8.0)
            self.chip_anchor[dt] = (cx, self.YP(self.closes[idx]))
        for dt in dts:
            if dt not in self.chip_anchor:
                continue
            nums = [i for i, it in enumerate(self.sig_items) if it["d"] == dt]
            n = len(nums)
            cx, cy = self.chip_anchor[dt]
            step = 26.0
            if n > 1:
                step = min(step, max(2 * self.chip_r + 3.0, (cy - 18.0 - (self.P1_T + 12)) / (n - 1)))
            for k, i in enumerate(nums):
                y = cy - 16.0 - (n - 1 - k) * step
                self.chip_pos[i] = (cx, max(y, self.P1_T + 12))

    # ── 좌표 ──
    def X(self, i):
        return self.CL + (self.CR - self.CL - self.RPAD) * i / (self.NPTS - 1)

    def XI(self, u):
        i = min(int(math.floor(u)), self.NPTS - 2)
        f = u - i
        return self.X(i) + (self.X(i + 1) - self.X(i)) * f

    def YP(self, v):
        return self.P1_B - (v - self.P_LO) / (self.P_HI - self.P_LO) * (self.P1_B - self.P1_T)

    def YM(self, v):
        return self.P2_B - (v - self.M_LO) / (self.M_HI - self.M_LO) * (self.P2_B - self.P2_T)

    @property
    def Y0M(self):
        return self.YM(0.0)

    # ── 이벤트 탐색 ──
    def _find_events(self):
        ev = []
        ma_crosses = find_crosses(self.closes, self.ma)
        md_crosses = find_crosses(self.macd, self.sig)
        sig_dates = sorted(d for d in self.sig_map if self.dates[0] <= d <= self.dates[-1])

        if ma_crosses:
            i0, f, i = ma_crosses[-1]
            ev.append({
                "kind": "ma", "idx": i, "frac": f, "panel": "p",
                "x": self.X(i0) + (self.X(i) - self.X(i0)) * f,
                "y": self.YP(self.ma[i0] + (self.ma[i] - self.ma[i0]) * f),
                "date": self.dates[i],
                "title": "20일선 상향 돌파",
                "sub": f"{fmt_date(self.dates[i])} 종가 {self.closes[i]:,} · 20일선 {self.ma[i]:,.0f}",
            })
        elif sig_dates:
            ev.append(self._signal_event(sig_dates[-1], "p"))

        if md_crosses:
            i0, f, i = md_crosses[-1]
            s0, s1 = self.sig[i0], self.sig[i]
            ev.append({
                "kind": "macd", "idx": i, "frac": f, "panel": "m",
                "x": self.X(i0) + (self.X(i) - self.X(i0)) * f,
                "y": self.YM(s0 + (s1 - s0) * f),
                "date": self.dates[i],
                "title": "MACD 골든크로스",
                "sub": f"{fmt_date(self.dates[i])} · {self.macd[i]:,.1f} > Signal {self.sig[i]:,.1f}",
            })
        elif sig_dates:
            ev.append(self._signal_event(sig_dates[-1], "m"))
        return ev

    def _signal_event(self, date, panel):
        i = self.dates.index(date)
        labels = [x for x in self.sig_map.get(date, []) if x]
        # 돌파 관련 신호를 앞세우고 최대 3개
        pri = [x for x in labels if ("20일선" in x or "MACD" in x)]
        rest = [x for x in labels if x not in pri]
        shown = (pri + rest)[:3]
        lab = ", ".join(shown)
        if len(labels) > len(shown):
            lab += f" 외 {len(labels) - len(shown)}건"
        y = self.YP(self.closes[i]) if panel == "p" else self.YM(self.macd[i])
        return {
            "kind": "signal", "idx": i, "frac": 0.0, "panel": panel,
            "x": self.X(i), "y": y, "date": date,
            "title": "스캔 시그널 포착",
            "sub": f"{fmt_date(date)} · {lab}" if lab else f"{fmt_date(date)} 스캔 시그널",
        }

    # ── 타이밍 스케줄 ──
    def head_pos(self, t):
        if t <= self.T_DRAW0:
            return -1.0
        if t >= self.T_DRAW1:
            return float(self.NPTS - 1)
        if t <= self.T_B:
            p = ease_in_out((t - self.T_DRAW0) / max(1e-6, self.T_B - self.T_DRAW0))
            return self.UB * p
        p = ease_out((t - self.T_B) / max(1e-6, self.T_DRAW1 - self.T_B))
        return self.UB + (self.NPTS - 1 - self.UB) * p

    def _reach_time(self, idx):
        lo, hi = self.T_DRAW0, self.T_DRAW1
        for _ in range(40):
            mid = (lo + hi) / 2
            if self.head_pos(mid) < idx:
                lo = mid
            else:
                hi = mid
        return hi

    def _schedule(self):
        times = {}
        for e in self.events:
            key = (e["kind"], e["idx"])
            if key not in times:
                times[key] = self._reach_time(e["idx"])
        # 이벤트가 너무 이르면 카드가 그려지기 전에 뜨므로 최소 시각을 둔다
        order = 0
        for e in self.events:
            t = times[(e["kind"], e["idx"])]
            e["reveal"] = max(t, 1.15) + 0.10 * order
            order += 1
        self.reveal_max = max(e["reveal"] for e in self.events) if self.events else 2.6

    # ── 텍스트/도형 ──
    def F(self, size, bold=True):
        key = (round(size, 1), bold)
        if key not in self._fc:
            path = self.font_bold if bold else self.font_reg
            self._fc[key] = ImageFont.truetype(path, int(round(size * SS)))
        return self._fc[key]

    @staticmethod
    def px(v):
        return v * SS

    def text(self, xy, s, size, color, bold=True, anchor="la", ls=0.0, stroke=0, stroke_fill=None):
        d, px = self.txt_draw, self.px
        f = self.F(size, bold)
        if ls == 0:
            d.text((px(xy[0]), px(xy[1])), s, font=f, fill=color, anchor=anchor,
                   stroke_width=int(stroke * SS), stroke_fill=stroke_fill)
            return 0
        widths = [d.textlength(ch, font=f) / SS for ch in s]
        total = sum(widths) + ls * (len(s) - 1)
        x = xy[0]
        if anchor[0] == "m":
            x -= total / 2
        elif anchor[0] == "r":
            x -= total
        for ch, w in zip(s, widths):
            d.text((px(x), px(xy[1])), ch, font=f, fill=color, anchor="l" + anchor[1],
                   stroke_width=int(stroke * SS), stroke_fill=stroke_fill)
            x += w + ls
        return total

    def tw(self, s, size, bold=True, ls=0.0):
        f = self.F(size, bold)
        return sum(self.txt_draw.textlength(ch, font=f) / SS for ch in s) + ls * (len(s) - 1)

    def rrect(self, d, box, r, fill=None, outline=None, width=1):
        px = self.px
        d.rounded_rectangle([px(box[0]), px(box[1]), px(box[2]), px(box[3])],
                            radius=px(r), fill=fill, outline=outline,
                            width=max(1, int(width * SS)))

    def seg(self, d, pts, color, w, cap=True):
        if len(pts) < 2:
            return
        px = self.px
        d.line([(px(x), px(y)) for x, y in pts], fill=color, width=max(1, int(w * SS)), joint="curve")
        if cap:
            for (x, y) in (pts[0], pts[-1]):
                r = w / 2
                d.ellipse([px(x - r), px(y - r), px(x + r), px(y + r)], fill=color)

    def dashed(self, d, pts, color, w, on=8.0, off=6.5):
        if len(pts) < 2:
            return
        px = self.px
        period = on + off
        dist = 0.0
        for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
            ln = math.hypot(x1 - x0, y1 - y0)
            if ln <= 1e-6:
                continue
            t = 0.0
            while t < ln:
                phase = (dist + t) % period
                if phase < on:
                    run = min(on - phase, ln - t)
                    ax, ay = x0 + (x1 - x0) * (t / ln), y0 + (y1 - y0) * (t / ln)
                    bx, by = x0 + (x1 - x0) * ((t + run) / ln), y0 + (y1 - y0) * ((t + run) / ln)
                    d.line([(px(ax), px(ay)), (px(bx), px(by))], fill=color,
                           width=max(1, int(w * SS)))
                    t += run
                else:
                    t += min(period - phase, ln - t)
            dist += ln

    # ── 배경/점유맵 ──
    def _make_bg(self):
        h, w = H * SS, W * SS
        px = self.px
        ys = np.linspace(0, 1, h, dtype=np.float32)[:, None]
        top = np.array(BG_TOP, dtype=np.float32)
        bot = np.array(BG_BOT, dtype=np.float32)
        arr = top[None, None, :] * (1 - ys[..., None]) + bot[None, None, :] * ys[..., None]
        arr = np.repeat(arr, w, axis=1).astype(np.uint8)
        img = Image.fromarray(arr, "RGB")
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov, "RGBA")
        od.ellipse([px(1110 - 340), px(-210), px(1110 + 340), px(430)], fill=(29, 158, 117, 9))
        od.ellipse([px(1110 - 215), px(-125), px(1110 + 215), px(300)], fill=(29, 158, 117, 7))
        od.ellipse([px(-270), px(440), px(290), px(990)], fill=(42, 85, 74, 6))
        img.paste(ov, (0, 0), ov)
        return img

    def _build_occ(self):
        im = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(im)
        for vals, fn in ((self.closes, self.YP), (self.ma, self.YP),
                         (self.macd, self.YM), (self.sig, self.YM)):
            d.line([(self.X(i), fn(vals[i])) for i in range(self.NPTS)], fill=255, width=10)
        bw = max(3.0, (self.X(1) - self.X(0)) * 0.30)
        for i in range(self.NPTS):
            y = self.YM(self.hist[i])
            d.rectangle([self.X(i) - bw / 2 - 3, min(y, self.Y0M) - 3,
                         self.X(i) + bw / 2 + 3, max(y, self.Y0M) + 3], fill=255)
        for pos in self.chip_pos:
            if pos:
                x, y = pos
                d.ellipse([x - 17, y - 17, x + 17, y + 17], fill=255)
        return np.asarray(im) > 0

    # ── 그리기 ──
    def fill_area(self, img, pts, alpha=52):
        if len(pts) < 3:
            return
        px = self.px
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).polygon([(px(x), px(y)) for x, y in pts], fill=255)
        m = np.asarray(mask, dtype=np.float32) / 255.0
        h, w = m.shape
        rows = np.arange(h, dtype=np.float32)
        y0, y1 = px(self.P1_T), px(self.P1_B)
        rel = np.clip((rows - y0) / max(1.0, (y1 - y0)), 0, 1)[:, None]
        a = (1 - rel) ** 1.1 * alpha
        overlay = np.zeros((h, w, 4), dtype=np.uint8)
        overlay[..., 0], overlay[..., 1], overlay[..., 2] = MINT
        overlay[..., 3] = (m * a).astype(np.uint8)
        ov = Image.fromarray(overlay, "RGBA")
        img.paste(ov, (0, 0), ov)

    def partial(self, vals, u, interp=True):
        if u < 0:
            return []
        i = int(math.floor(u))
        f = u - i
        pts = [(self.X(k), vals[k]) for k in range(0, min(i, self.NPTS - 1) + 1)]
        if interp and i < self.NPTS - 1:
            x = self.X(i) + (self.X(i + 1) - self.X(i)) * f
            y = vals[i] + (vals[i + 1] - vals[i]) * f
            pts.append((x, y))
        return pts

    # 헤더
    def draw_header(self, t):
        a = ease_out((t - 0.02) / 0.5)
        if a <= 0:
            return
        dy = 8 * (1 - a)
        self.text((72, 30 + dy), "머니플랜 시그널", 15, rgba(MINT_D, 235 * a), True, ls=0.6)
        lx = 72 + self.tw("머니플랜 시그널", 15, True, 0.6) + 9
        self.txt_draw.ellipse([self.px(lx), self.px(38 + dy), self.px(lx + 4), self.px(42 + dy)],
                              fill=rgba(MINT, 200 * a))
        self.text((lx + 10, 30 + dy),
                  f"일봉 {WIN}거래일 · {fmt_date(self.dates[0])} ~ {fmt_date(self.dates[-1])}",
                  15, rgba(MUTED, 220 * a), False, ls=0.2)

        yt = 62 - 8 * (1 - a)
        self.text((72, yt), self.name, 35, rgba(DEEP, 255 * a), True, ls=-0.4)
        w1 = self.tw(self.name, 35, True, -0.4)
        self.text((72 + w1 + 9, yt + 8), f"({self.code})", 21, rgba(MUTED, 235 * a), True)
        w2 = self.tw(f"({self.code})", 21, True)
        kinds = set(self.cross_types)
        if kinds == {"ma", "macd"}:
            sub = "· 이평선·MACD 돌파"
        elif kinds == {"ma"}:
            sub = "· 20일선 돌파"
        elif kinds == {"macd"}:
            sub = "· MACD 골든크로스"
        else:
            sub = "· 스캔 시그널"
        if self.sig_items:
            sub += f" + 신호 {len(self.sig_items)}건"
        self.text((72 + w1 + 19 + w2, yt), sub, 30, rgba(TEXT, 250 * a), True, ls=-0.4)

    def draw_header_right(self, t):
        a = ease_out((t - (self.T_B - 0.55)) / 0.45)
        if a <= 0:
            return
        dy = 10 * (1 - a)
        last, ma_last = self.closes[-1], self.ma[-1]
        self.text((1130, 14 + dy), f"{fmt_date(self.dates[-1])} 종가", 13,
                  rgba(MUTED, 225 * a), False, anchor="ra", ls=0.2)
        won_w = self.tw("원", 17, True)
        self.text((1130, 74 + dy), "원", 17, rgba(DEEP, 225 * a), True, anchor="rs")
        self.text((1130 - won_w - 7, 74 + dy), f"{last:,}", 36, rgba(DEEP, 255 * a), True,
                  anchor="rs", ls=-0.6)
        ref = max((e for e in self.events if e["kind"] in ("ma", "macd")),
                  key=lambda e: e["idx"], default=None)
        crosses = ref is not None
        if ref is None and self.events:
            ref = max(self.events, key=lambda e: e["idx"])
        days = self.NPTS - 1 - ref["idx"] if ref else 0
        word = "돌파" if crosses else "시그널"
        when = "당일" if days == 0 else f"후 {days}거래일째"
        side = "위" if last >= ma_last else "아래"
        col = ACCENT if last >= ma_last else MUTED
        self.text((1130, 98 + dy), f"{word} {when} 20일선({ma_last:,.0f}) {side}", 12.5,
                  rgba(col, 235 * a), True, anchor="ra")

    # 축/범례
    def draw_axes(self, t):
        a = ease_out(t / self.T_AXIS)
        if a <= 0:
            return
        d = ImageDraw.Draw(self.bg, "RGBA")
        px, CL, CR = self.px, self.CL, self.CR
        for v in self.P_TICKS:
            y = self.YP(v)
            d.line([(px(CL), px(y)), (px(CR), px(y))], fill=rgba(GRID, 215 * a),
                   width=max(1, int(1 * SS)))
            self.text((CL - 14, y), f"{v:,.0f}", 12.5, rgba(SOFT, 235 * a), False, anchor="rm")
        for v in self.M_TICKS:
            y = self.YM(v)
            d.line([(px(CL), px(y)), (px(CR), px(y))], fill=rgba(GRID, 215 * a),
                   width=max(1, int(1 * SS)))
            lab = f"{v:,.1f}" if self.M_DEC else f"{v:,.0f}"
            self.text((CL - 14, y), lab, 12.5, rgba(SOFT, 235 * a), False, anchor="rm")
        d.line([(px(CL), px(self.Y0M)), (px(CR), px(self.Y0M))],
               fill=rgba((196, 212, 204), 235 * a), width=max(1, int(1.3 * SS)))
        self.text((CL - 14, self.Y0M), "0", 12.5, rgba(SOFT, 245 * a), True, anchor="rm")

        self.text((72, self.P1_T - 24), "주가 · 20일 이평선", 12.5, rgba(MUTED, 230 * a), True, ls=0.4)
        self.text((72, self.P2_T - 24), "MACD (12, 26, 9)", 12.5, rgba(MUTED, 230 * a), True, ls=0.4)

    def draw_legend(self, t):
        a = ease_out((t - 0.22) / 0.5)
        if a <= 0:
            return
        d = ImageDraw.Draw(self.bg, "RGBA")
        px = self.px
        x = 292
        d.line([(px(x), px(self.P1_T - 18.5)), (px(x + 20), px(self.P1_T - 18.5))],
               fill=rgba(DEEP, 240 * a), width=int(3.2 * SS))
        self.text((x + 27, self.P1_T - 26), "주가", 12.5, rgba(MUTED, 225 * a), False)
        x2 = x + 27 + self.tw("주가", 12.5, False) + 18
        self.dashed(d, [(x2, self.P1_T - 18.5), (x2 + 20, self.P1_T - 18.5)],
                    rgba(GOLD, 240 * a), 2.4, on=6, off=4)
        self.text((x2 + 27, self.P1_T - 26), "20일선", 12.5, rgba(MUTED, 225 * a), False)

        x = 190
        d.line([(px(x), px(self.P2_T - 18.5)), (px(x + 20), px(self.P2_T - 18.5))],
               fill=rgba(MINT, 245 * a), width=int(3.2 * SS))
        self.text((x + 27, self.P2_T - 26), "MACD", 12.5, rgba(MUTED, 225 * a), False)
        x2 = x + 27 + self.tw("MACD", 12.5, False) + 18
        d.line([(px(x2), px(self.P2_T - 18.5)), (px(x2 + 20), px(self.P2_T - 18.5))],
               fill=rgba(DEEP, 230 * a), width=int(2.4 * SS))
        self.text((x2 + 27, self.P2_T - 26), "Signal", 12.5, rgba(MUTED, 225 * a), False)
        x3 = x2 + 27 + self.tw("Signal", 12.5, False) + 18
        d.rectangle([px(x3), px(self.P2_T - 22.5), px(x3 + 9), px(self.P2_T - 14.5)],
                    fill=rgba(MINT, 120 * a))
        self.text((x3 + 15, self.P2_T - 26), "히스토그램", 12.5, rgba(MUTED, 225 * a), False)

    def _label_rows(self):
        """날짜 눈금이 서로 겹치지 않도록 둘째 줄로 내리는 인덱스를 정한다."""
        rows = {}
        for i in sorted(self.XL_IDX, key=lambda k: -self.X(k)):
            for r in (0, 1):
                if all(rows.get(j, 0) != r or abs(self.X(i) - self.X(j)) >= 44 for j in rows):
                    rows[i] = r
                    break
            else:
                rows[i] = 0
        return rows

    def draw_xlabels(self, t, u):
        a = ease_out((t - 0.2) / 0.45)
        if a <= 0:
            return
        base_y = 606
        ev_idx = getattr(self, "strong_idx", {e["idx"] for e in self.events})
        rows = getattr(self, "_rows", None)
        if rows is None:
            rows = self._rows = self._label_rows()
        for i in self.XL_IDX:
            y = base_y + (16 if rows.get(i) == 1 else 0)
            fade = clamp01((u - i + 2.2) / 2.2) if u < self.NPTS - 1 else 1.0
            if i in ev_idx:
                self.text((self.X(i), y), fmt_date(self.dates[i]), 13.5,
                          rgba(ACCENT, 255 * a * fade), True, anchor="ma", ls=0.2)
            elif i == self.NPTS - 1:
                self.text((self.X(i), y), fmt_date(self.dates[i]), 13,
                          rgba(DEEP, 245 * a * fade), True, anchor="ma")
            else:
                self.text((self.X(i), y), fmt_date(self.dates[i]), 12.5,
                          rgba(MUTED, 215 * a * fade), False, anchor="ma")

    def draw_top(self, t, img):
        u = self.head_pos(t)
        if u <= 0:
            return
        d = ImageDraw.Draw(img, "RGBA")
        px = self.px
        pv = self.partial(self.closes, u)
        if len(pv) >= 3:
            area = [(x, self.YP(v)) for x, v in pv] + [(pv[-1][0], self.P1_B), (pv[0][0], self.P1_B)]
            self.fill_area(img, area, 46)
        d = ImageDraw.Draw(img, "RGBA")
        mv = [(x, self.YP(v)) for x, v in self.partial(self.ma, u)]
        self.dashed(d, mv, rgba(GOLD, 240), 2.6, on=9, off=6)
        pp = [(x, self.YP(v)) for x, v in pv]
        self.seg(d, pp, rgba(MINT, 40), 10)
        self.seg(d, pp, rgba(DEEP, 255), 4.2)

        hx, hy = pp[-1]
        if u < self.NPTS - 1.001:
            rr = 7.5
            d.ellipse([px(hx - rr), px(hy - rr), px(hx + rr), px(hy + rr)],
                      fill=(255, 255, 255, 255), outline=rgba(ACCENT, 210), width=int(2 * SS))
        else:
            rr = 5.2
            d.ellipse([px(hx - rr), px(hy - rr), px(hx + rr), px(hy + rr)],
                      fill=(255, 255, 255, 255), outline=rgba(DEEP, 255), width=int(2.6 * SS))

    def draw_bottom(self, t, img):
        u = self.head_pos(t)
        if u <= 0:
            return
        d = ImageDraw.Draw(img, "RGBA")
        px = self.px
        bw = max(3.0, (self.X(1) - self.X(0)) * 0.30)
        for i in range(self.NPTS):
            grow = clamp01(u - i + 0.15)
            if grow <= 0:
                continue
            hh = abs(self.YM(self.hist[i]) - self.Y0M) * ease_out(grow)
            if self.hist[i] >= 0:
                d.rectangle([px(self.X(i) - bw / 2), px(self.Y0M - hh),
                             px(self.X(i) + bw / 2), px(self.Y0M)], fill=rgba(MINT, 105))
            else:
                d.rectangle([px(self.X(i) - bw / 2), px(self.Y0M),
                             px(self.X(i) + bw / 2), px(self.Y0M + hh)], fill=rgba(NEG, 90))

        sv = [(x, self.YM(v)) for x, v in self.partial(self.sig, u)]
        self.seg(d, sv, rgba(DEEP, 235), 2.6)
        mv = [(x, self.YM(v)) for x, v in self.partial(self.macd, u)]
        self.seg(d, mv, rgba(MINT, 55), 9)
        self.seg(d, mv, rgba(MINT, 255), 4.2)

        hx, hy = mv[-1]
        if u < self.NPTS - 1.001:
            rr = 7.5
            d.ellipse([px(hx - rr), px(hy - rr), px(hx + rr), px(hy + rr)],
                      fill=(255, 255, 255, 255), outline=rgba(ACCENT, 210), width=int(2 * SS))
        else:
            rr = 4.6
            d.ellipse([px(hx - rr), px(hy - rr), px(hx + rr), px(hy + rr)],
                      fill=(255, 255, 255, 255), outline=rgba(MINT_D, 255), width=int(2.4 * SS))

    def draw_markers(self, t, img):
        d = ImageDraw.Draw(img, "RGBA")
        px = self.px
        for e in self.events:
            age = t - e["reveal"]
            if age < 0:
                continue
            band = ease_out(age / 0.45)
            x = e["x"]
            wband = (self.X(1) - self.X(0)) * 0.38
            d.rectangle([px(x - wband), px(self.P1_T), px(x + wband), px(self.P2_B)],
                        fill=(224, 90, 43, int(10 * band)))
            if e["kind"] in ("ma", "macd"):
                for ring in range(3):
                    rt = (age - ring * 0.20) / 0.85
                    if 0 <= rt <= 1:
                        r = 8 + 26 * ease_out(rt)
                        al = 205 * (1 - rt) ** 1.6
                        d.ellipse([px(x - r), px(e["y"] - r), px(x + r), px(e["y"] + r)],
                                  outline=rgba(ACCENT, al), width=int(2.4 * SS))
            s = ease_back(age / 0.30, 2.4)
            r = 7.4 * max(0.15, s)
            d.ellipse([px(x - r), px(e["y"] - r), px(x + r), px(e["y"] + r)],
                      fill=(255, 255, 255, 255), outline=rgba(ACCENT, 255), width=int(2.6 * SS))
            r2 = r * 0.42
            d.ellipse([px(x - r2), px(e["y"] - r2), px(x + r2), px(e["y"] + r2)], fill=rgba(ACCENT, 255))

    def callout(self, rect, cx, cy, title, sub, alpha=1.0, dy=0.0):
        x0, y0, x1, y1 = rect
        y0, y1 = y0 + dy, y1 + dy
        rect = (x0, y0, x1, y1)
        pad_x = 13
        edges = [((x0 + x1) / 2, y1), ((x0 + x1) / 2, y0), (x1, (y0 + y1) / 2), (x0, (y0 + y1) / 2)]
        ex, ey = min(edges, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
        dx, dy2 = cx - ex, cy - ey
        ln = math.hypot(dx, dy2) or 1.0
        sx, sy = ex + dx / ln * 4, ey + dy2 / ln * 4
        tx, ty = cx - dx / ln * 11, cy - dy2 / ln * 11
        d = ImageDraw.Draw(self.bg, "RGBA")
        self.dashed(d, [(sx, sy), (tx, ty)], rgba(ACCENT, 130 * alpha), 1.2, on=3.5, off=3.0)

        w, h = x1 - x0, y1 - y0
        sh = Image.new("RGBA", (int(w * SS) + 60, int(h * SS) + 60), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sd.rounded_rectangle([30, 33, 30 + w * SS, 33 + h * SS], radius=9 * SS,
                             fill=(42, 85, 74, int(42 * alpha)))
        sh = sh.filter(ImageFilter.GaussianBlur(7 * SS))
        self.bg.paste(sh, (int(self.px(x0) - 30), int(self.px(y0) - 30)), sh)

        d = ImageDraw.Draw(self.bg, "RGBA")
        self.rrect(d, rect, 9, fill=(255, 255, 255, int(252 * alpha)))
        d.rectangle([self.px(x0 + 0.8), self.px(y0 + 7), self.px(x0 + 3.6), self.px(y1 - 7)],
                    fill=rgba(ACCENT, 255 * alpha))
        self.text((x0 + pad_x + 3, y0 + 7.5), title, 16.5, rgba(ACCENT, 255 * alpha), True, ls=0.1)
        self.text((x0 + pad_x + 3, y0 + 29), sub, 12.2, rgba(TEXT, 228 * alpha), False)

    def card_size(self, title, sub):
        return (max(self.tw(title, 16.5, True, 0.1), self.tw(sub, 12.2, False)) + 13 * 2 + 10, 48)

    def place_card(self, cx, cy, w, h, bounds, pref=None):
        gap = 20
        cands = [
            (cx - gap - w, cy - 16 - h), (cx - gap - w, cy + 16),
            (cx + gap, cy - 16 - h), (cx + gap, cy + 16),
            (cx - w / 2, cy - gap - h), (cx - w / 2, cy + gap),
            (cx - gap - w, cy - h / 2), (cx + gap, cy - h / 2),
            (cx - gap - w - 30, cy - 34 - h), (cx - w / 2 - 40, cy - 52 - h),
            (cx - gap - w - 60, cy - 22 - h), (cx - gap - w - 20, cy + 26),
            (cx - w / 2, cy - 66 - h),
        ]
        if self.sig_items:
            # 신호 마커와의 겹침만 피하면 되는 빈 자리를 더 넓게 찾는다
            x0b, y0b, x1b, y1b = bounds[0], bounds[1], bounds[2], bounds[3]
            xs = [x0b + (x1b - x0b - w) * k / 6 for k in range(7)]
            ys = [y0b + (y1b - y0b - h) * k / 3 for k in range(4)]
            cands = [(x, y) for y in ys for x in xs] + cands
        best, best_s = None, None
        for k, (x0, y0) in enumerate(cands):
            x1, y1 = x0 + w, y0 + h
            if x0 < bounds[0] or x1 > bounds[2] or y0 < bounds[1] or y1 > bounds[3]:
                continue
            ov = self.occ[int(max(0, y0)) // 2:int(y1) // 2 + 1,
                          int(max(0, x0)) // 2:int(x1) // 2 + 1].sum()
            dist = math.hypot((x0 + x1) / 2 - cx, (y0 + y1) / 2 - cy)
            s = ov * 110 + dist * 0.30 + (0 if (pref is None or k == pref) else 6)
            # 번호 마커는 카드에 가리면 안 된다
            for pos in self.chip_pos:
                if pos and x0 - 8 <= pos[0] <= x1 + 8 and y0 - 8 <= pos[1] <= y1 + 8:
                    s += 1e9
            if best_s is None or s < best_s:
                best, best_s = (x0, y0, x1, y1), s
        if best is None:
            x0 = min(max(cx - w - gap, bounds[0]), bounds[2] - w)
            y0 = min(max(cy - h - 14, bounds[1]), bounds[3] - h)
            best = (x0, y0, x0 + w, y0 + h)
        return best

    def draw_callouts(self, t):
        placed = []
        for e in self.events:
            age = t - e["reveal"] - 0.15
            if age <= 0:
                continue
            w, h = self.card_size(e["title"], e["sub"])
            r = self.place_card(e["x"], e["y"], w, h, self._card_bounds(e, w),
                                pref=None if self.sig_items else 0)
            p = ease_out(age / 0.26)
            self.callout(r, e["x"], e["y"], e["title"], e["sub"], p, dy=-10 * (1 - p))
            placed.append(r)

    def _card_bounds(self, e, w):
        bounds = ((self.CL - 6, self.P1_T - 8, self.CR - 4, self.P1_B - 6)
                  if e["panel"] == "p"
                  else (self.CL - 6, self.P2_T - 4, self.CR - 4, self.P2_B - 2))
        if self.sig_items and e["panel"] == "p":
            # 번호 마커 열(오른쪽)을 침범하지 않도록 카드 오른쪽 한계를 당긴다
            xs = [p[0] for p in self.chip_pos if p]
            if xs:
                bounds = (bounds[0], bounds[1],
                          max(bounds[0] + w + 20, min(xs) - 14), bounds[3])
        return bounds

    # ── 마지막 6초: 화면 중앙 클로즈업 카드 ──
    def _closeup_plan(self):
        """클로즈업 카드에 담을 내용과 배치를 정한다."""
        if self.sig_items:
            n_all = len(self.sig_items)
            cap = 30
            shown = self.sig_items[-cap:] if n_all > cap else list(self.sig_items)
            extra = n_all - len(shown)
            n = len(shown)
            if n <= 8:
                cols = 1
            elif n <= 20:
                cols = 2
            else:
                cols = 3
            rows = int(math.ceil(n / cols)) if n else 1
            body_top = 114.0
            padb = 26.0
            avail = CARD_MAX_H - body_top - padb
            row_h = min(48.0, avail / rows)
            if cols == 1:
                name_sz = 25.0
            elif cols == 2:
                name_sz = min(22.0, max(15.0, row_h * 0.52))
            else:
                name_sz = min(19.0, max(14.0, row_h * 0.50))
            date_sz = max(13.5, min(16.0, row_h * 0.34))
            badge_r = max(11.5, min(15.5, row_h * 0.33))
            card_h = body_top + rows * row_h + padb
            return {"mode": "signals", "items": shown, "n": n, "extra": extra,
                    "cols": cols, "rows": rows, "row_h": row_h, "name_sz": name_sz,
                    "date_sz": date_sz, "badge_r": badge_r,
                    "body_top": body_top, "card_h": card_h}
        if self.events:
            evs = [{"title": e["title"], "sub": e["sub"], "kind": e["kind"]}
                   for e in self.events]
            n = len(evs)
            body_top = 114.0
            padb = 26.0
            avail = CARD_MAX_H - body_top - padb
            row_h = min(84.0, avail / n)
            card_h = body_top + n * row_h + padb
            return {"mode": "events", "items": evs, "n": n, "row_h": row_h,
                    "body_top": body_top, "card_h": card_h}
        return None

    def _build_closeup_card(self):
        """클로즈업 카드를 SS 배율로 직접 렌더링해 둔다(글씨가 선명하게)."""
        plan = self._closeup_plan()
        if plan is None:
            return
        cw = CARD_W
        ch = float(math.ceil(plan["card_h"]))
        pad = CARD_PAD
        fw, fh = cw + pad * 2, ch + pad * 2
        img = Image.new("RGBA", (int(fw * SS), int(fh * SS)), (0, 0, 0, 0))

        # 은은한 그림자
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sd.rounded_rectangle([pad * SS, (pad + 12) * SS, (pad + cw) * SS, (pad + ch + 12) * SS],
                             radius=26 * SS, fill=(4, 18, 13, 130))
        sh = sh.filter(ImageFilter.GaussianBlur(14 * SS))
        img.alpha_composite(sh)

        d = ImageDraw.Draw(img, "RGBA")
        P = pad
        d.rounded_rectangle([P * SS, P * SS, (P + cw) * SS, (P + ch) * SS],
                            radius=24 * SS, fill=(253, 255, 254, 255),
                            outline=rgba(DEEP, 95), width=max(1, int(1.6 * SS)))

        def tx(x, y, s, size, color, bold=True, anchor="la", ls=0.0):
            f = self.F(size, bold)
            if ls == 0:
                d.text(((P + x) * SS, (P + y) * SS), s, font=f, fill=color, anchor=anchor)
                return 0.0
            widths = [d.textlength(c, font=f) / SS for c in s]
            total = sum(widths) + ls * max(0, len(s) - 1)
            xx = x
            if anchor[0] == "m":
                xx -= total / 2
            elif anchor[0] == "r":
                xx -= total
            for c, w in zip(s, widths):
                d.text(((P + xx) * SS, (P + y) * SS), c, font=f, fill=color,
                       anchor="l" + anchor[1])
                xx += w + ls
            return total

        def twid(s, size, bold=True, ls=0.0):
            f = self.F(size, bold)
            if ls == 0:
                return d.textlength(s, font=f) / SS
            return sum(d.textlength(c, font=f) / SS for c in s) + ls * max(0, len(s) - 1)

        PADX = 40.0
        xr = cw - PADX

        # 헤더 1줄: 브랜드 라벨(왼쪽) + 기간·KIS 스캔(오른쪽)
        tx(PADX, 22, "머니플랜 시그널", 14.5, rgba(MINT_D, 255), True, ls=0.8)
        if plan["mode"] == "signals":
            sub = self.sig_sub
            if plan["extra"] > 0:
                sub += f" · 최신 {plan['n']}건 외 {plan['extra']}건"
            head_word = self.sig_title
            head_num = f"{len(self.sig_items)}건"
        else:
            sub = f"일봉 {WIN}거래일 · {fmt_date(self.dates[0])} ~ {fmt_date(self.dates[-1])}"
            has_cross = any(it["kind"] in ("ma", "macd") for it in plan["items"])
            head_word = "돌파 신호" if has_cross else "스캔 신호"
            head_num = f"{plan['n']}건"
        tx(xr - twid(sub, 14.5, False), 24, sub, 14.5, rgba(MUTED, 235), False)

        # 헤더 2줄: 종목명 (코드) + 최근 매수 신호 N건
        tx(PADX, 42, self.name, 37.0, rgba(DEEP, 255), True, ls=-0.4)
        w_name = twid(self.name, 37.0, True, -0.4)
        tx(PADX + w_name + 10, 57, f"({self.code})", 20.0, rgba(MUTED, 240), True)
        w_num = twid(head_num, 24.0, True, -0.3)
        tx(xr - w_num, 48, head_num, 24.0, rgba(ACCENT, 255), True, ls=-0.3)
        w_word = twid(head_word, 17.0, True)
        tx(xr - w_num - 8 - w_word, 53, head_word, 17.0, rgba(MUTED, 245), True)

        # 구분선
        body_top = plan["body_top"]
        d.line([((P + PADX) * SS, (P + 102) * SS), ((P + cw - PADX) * SS, (P + 102) * SS)],
               fill=rgba(GRID, 235), width=max(1, int(1.1 * SS)))

        if plan["mode"] == "signals":
            items = plan["items"]
            cols, rows = plan["cols"], plan["rows"]
            row_h = plan["row_h"]
            name_sz, date_sz, badge_r = plan["name_sz"], plan["date_sz"], plan["badge_r"]
            inner_w = cw - 2 * PADX
            gap = 30.0 if cols == 2 else (18.0 if cols == 3 else 0.0)
            col_w = (inner_w - gap * (cols - 1)) / cols
            per_col = int(math.ceil(len(items) / cols)) if items else 1
            date_w = twid("12/16", date_sz, False)
            for idx, it in enumerate(items):
                c = idx // per_col
                r_i = idx % per_col
                col_items = items[c * per_col:(c + 1) * per_col]
                x_col = PADX + c * (col_w + gap)
                ry = body_top + r_i * row_h
                cy = ry + row_h / 2.0
                cx = x_col + badge_r
                d.ellipse([(P + cx - badge_r) * SS, (P + cy - badge_r) * SS,
                           (P + cx + badge_r) * SS, (P + cy + badge_r) * SS],
                          fill=rgba(ACCENT, 255))
                num = str(idx + 1)
                nsz = badge_r * (1.05 if len(num) == 1 else 0.88)
                tx(cx, cy + 0.4, num, nsz, (255, 255, 255, 255), True, anchor="mm")
                date_x = x_col + badge_r * 2 + 9
                tx(date_x, cy + 0.6, fmt_date(it["d"]), date_sz,
                   rgba(MUTED, 255), False, anchor="lm")
                name_x = date_x + date_w + 9
                avail_w = x_col + col_w - name_x
                nsz2 = name_sz
                w_txt = twid(it["name"], name_sz, True, -0.2)
                if w_txt > avail_w and w_txt > 0:
                    nsz2 = max(12.0, name_sz * avail_w / w_txt)
                tx(name_x, cy + 0.4, it["name"], nsz2, rgba(TEXT, 255), True,
                   anchor="lm", ls=-0.2)
                if r_i < len(col_items) - 1:
                    ly = ry + row_h
                    d.line([((P + x_col) * SS, (P + ly) * SS),
                            ((P + x_col + col_w) * SS, (P + ly) * SS)],
                           fill=rgba(GRID, 190), width=max(1, int(1.0 * SS)))
        else:
            items = plan["items"]
            row_h = plan["row_h"]
            for i, it in enumerate(items):
                ry = body_top + i * row_h
                cy = ry + row_h / 2.0
                r = min(18.0, row_h * 0.24)
                cx = PADX + r + 2
                d.ellipse([(P + cx - r) * SS, (P + cy - r) * SS,
                           (P + cx + r) * SS, (P + cy + r) * SS],
                          fill=rgba(ACCENT, 255))
                tx(cx, cy + 0.4, str(i + 1), r * 1.05, (255, 255, 255, 255), True, anchor="mm")
                x_t = PADX + 2 * r + 20
                ty = cy - min(24.0, row_h * 0.30)
                title_sz, sub_sz = 27.0, 16.5
                if row_h < 70:
                    title_sz, sub_sz = 23.0, 14.5
                tx(x_t, ty, it["title"], title_sz, rgba(ACCENT, 255), True, anchor="la", ls=-0.3)
                maxw = cw - PADX - x_t
                sw = twid(it["sub"], sub_sz, False)
                ssz = sub_sz if sw <= maxw or sw <= 0 else max(11.0, sub_sz * maxw / sw)
                tx(x_t, ty + title_sz * 1.28, it["sub"], ssz, rgba(TEXT, 235), False, anchor="la")
                if i < len(items) - 1:
                    ly = ry + row_h
                    d.line([((P + PADX) * SS, (P + ly) * SS),
                            ((P + cw - PADX) * SS, (P + ly) * SS)],
                           fill=rgba(GRID, 190), width=max(1, int(1.0 * SS)))

        self.card = img
        self.card_w = fw
        self.card_h = fh
        self.card_face = (cw, ch)

    def zoom_raw(self, t):
        """줌 전환 진행률(0→1, 선형)."""
        if t <= self.ZOOM_AT:
            return 0.0
        return clamp01((t - self.ZOOM_AT) / ZOOM_DUR)

    def _compose_closeup(self, base, tint_a, card_a, scale=1.0):
        """전체 차트 프레임 위에 틴트와 중앙 클로즈업 카드를 합성한다."""
        img = base.convert("RGBA")
        if tint_a > 0.0:
            ov = Image.new("RGBA", (W, H), TINT_RGB + (int(round(tint_a)),))
            img = Image.alpha_composite(img, ov)
        if self.card is not None and card_a > 0.0:
            tw_px = max(1, int(round(self.card_w * scale)))
            th_px = max(1, int(round(self.card_h * scale)))
            c = self.card.resize((tw_px, th_px), Image.LANCZOS)
            if card_a < 0.999:
                r, g, b, a = c.split()
                a = a.point(lambda v: int(round(v * card_a)))
                c = Image.merge("RGBA", (r, g, b, a))
            x = (W - tw_px) // 2
            y = (H - th_px) // 2
            img.alpha_composite(c, (x, y))
        return img.convert("RGB")

    def draw_signal_panel(self, t):
        """오른쪽 신호 목록 패널. 8건이 날짜 순서로 하나씩 켜진다."""
        if not self.sig_items:
            return
        a = ease_out((t - 2.15) / 0.45)
        if a <= 0:
            return
        n = len(self.sig_items)
        x0, x1 = 858.0, 1138.0
        y0 = 150.0
        y1 = min(594.0, y0 + 66.0 + n * 47.5)
        px = self.px

        sh = Image.new("RGBA", (int((x1 - x0) * SS) + 60, int((y1 - y0) * SS) + 60), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sd.rounded_rectangle([30, 33, 30 + (x1 - x0) * SS, 33 + (y1 - y0) * SS],
                             radius=10 * SS, fill=(42, 85, 74, int(38 * a)))
        sh = sh.filter(ImageFilter.GaussianBlur(6 * SS))
        self.bg.paste(sh, (int(px(x0) - 30), int(px(y0) - 30)), sh)

        d = ImageDraw.Draw(self.bg, "RGBA")
        self.rrect(d, (x0, y0, x1, y1), 10, fill=(255, 255, 255, int(252 * a)))
        d.rounded_rectangle([px(x0), px(y0), px(x1), px(y1)], radius=px(10),
                            outline=rgba((222, 237, 229), 255 * a), width=max(1, int(1.2 * SS)))

        self.text((x0 + 16, y0 + 12), self.sig_title, 14.5, rgba(DEEP, 255 * a), True, ls=-0.1)
        self.text((x1 - 16, y0 + 7), f"{n}건", 22, rgba(ACCENT, 255 * a), True, anchor="ra", ls=-0.5)
        self.text((x0 + 16, y0 + 33), self.sig_sub, 10.8, rgba(SOFT, 250 * a), False)
        d.line([(px(x0 + 14), px(y0 + 52)), (px(x1 - 14), px(y0 + 52))],
               fill=rgba(GRID, 240 * a), width=max(1, int(1 * SS)))

        top = y0 + 58
        step = min(47.5, (y1 - top - 6) / n)
        for i, it in enumerate(self.sig_items):
            ry = top + i * step
            age = t - self.sig_time(i)
            on = age >= 0
            if on:
                p = ease_out(age / 0.30)
                self.rrect(d, (x0 + 8, ry + 2, x1 - 8, ry + step - 7), 6,
                           fill=rgba(MINT, int(17 * p * a)))
                bar_y0, bar_y1 = ry + 9, max(ry + 9, ry + step - 14)
                d.rectangle([px(x0 + 8), px(bar_y0), px(x0 + 11), px(bar_y1)],
                            fill=rgba(ACCENT, int(235 * p * a)))
            cx = x0 + 27
            cy = ry + (step - 5) / 2
            if on:
                rt = clamp01(age / 0.9)
                if rt < 1:
                    r = 8.4 + 9 * ease_out(rt)
                    d.ellipse([px(cx - r), px(cy - r), px(cx + r), px(cy + r)],
                              outline=rgba(ACCENT, 190 * (1 - rt) ** 1.5 * a),
                              width=max(1, int(1.6 * SS)))
                col, tc = rgba(ACCENT, 255 * a), rgba((255, 255, 255), 255 * a)
            else:
                col, tc = rgba((226, 235, 230), 255 * a), rgba(SOFT, 255 * a)
            r = min(8.4, step * 0.32)
            d.ellipse([px(cx - r), px(cy - r), px(cx + r), px(cy + r)], fill=col)
            self.text((cx, cy + 0.4), str(i + 1), min(9.4, step * 0.34), tc, True, anchor="mm")
            self.text((x0 + 42, cy - 8), fmt_date(it["d"]), 10.8,
                      rgba(MUTED, 245 * a), False)
            self.text((x0 + 84, cy - 8.5), it["name"], min(13.2, step * 0.46),
                      rgba(TEXT if on else MUTED, 252 * a), not on)

    def draw_signal_chips(self, t, img):
        """차트 위 ①~⑧ 번호 마커. 같은 날 신호는 세로로 쌓아 겹치지 않는다."""
        if not self.sig_items:
            return
        d = ImageDraw.Draw(img, "RGBA")
        px = self.px
        for dt, (cx, cy) in self.chip_anchor.items():
            ys = [self.chip_pos[i][1] for i, it in enumerate(self.sig_items)
                  if it["d"] == dt and self.chip_pos[i] and t >= self.sig_time(i)]
            if not ys:
                continue
            d.line([(px(cx), px(min(ys) - 9)), (px(cx), px(cy))],
                   fill=rgba(ACCENT, 72), width=max(1, int(1.2 * SS)))
            d.ellipse([px(cx - 2.8), px(cy - 2.8), px(cx + 2.8), px(cy + 2.8)],
                      fill=rgba(ACCENT, 165))
        for i, it in enumerate(self.sig_items):
            pos = self.chip_pos[i]
            if not pos:
                continue
            age = t - self.sig_time(i)
            if age < 0:
                continue
            x, y = pos
            rt = clamp01(age / 0.85)
            if rt < 1:
                r = self.chip_r + 21 * ease_out(rt)
                d.ellipse([px(x - r), px(y - r), px(x + r), px(y + r)],
                          outline=rgba(ACCENT, 205 * (1 - rt) ** 1.6),
                          width=max(1, int(2.1 * SS)))
            s = ease_back(age / 0.26, 2.2)
            r = self.chip_r * max(0.18, s)
            d.ellipse([px(x - r), px(y - r), px(x + r), px(y + r)],
                      fill=(255, 255, 255, 255), outline=rgba(ACCENT, 255),
                      width=max(1, int(2.0 * SS)))
            self.text((x, y + 0.6), str(i + 1), self.chip_r * 0.98, rgba(ACCENT, 255), True, anchor="mm")

    def draw_footer(self, t):
        a = ease_out((t - 0.55) / 0.5)
        if a <= 0:
            return
        dy = 8 * (1 - a)
        d = ImageDraw.Draw(self.bg, "RGBA")
        px = self.px
        d.line([(px(72), px(640 + dy)), (px(1128), px(640 + dy))], fill=rgba(GRID, 235 * a),
               width=max(1, int(1.2 * SS)))
        d.ellipse([px(72), px(654 + dy), px(80), px(662 + dy)], fill=rgba(MINT, 255 * a))
        self.text((88, 651 + dy), "moneyplan.ai.kr", 18, rgba(DEEP, 250 * a), True, ls=0.1)
        self.text((600, 653 + dy), "돌파는 신호, 판단은 재무제표부터", 12.5, rgba(SOFT, 240 * a),
                  False, anchor="ma")
        self.text((1128, 653 + dy),
                  f"자료: 네이버 금융 일봉 {self.n}거래일 · {fmt_date(self.dates[-1])} 종가",
                  12.5, rgba(MUTED, 220 * a), False, anchor="ra")

    # ── 프레임 ──
    def _render_full(self, fi):
        """애니메이션·전체 화면(1200×676) 한 프레임."""
        t = fi / FPS
        self.bg = self.bg_base.copy()
        self.txt_layer = Image.new("RGBA", self.bg.size, (0, 0, 0, 0))
        self.txt_draw = ImageDraw.Draw(self.txt_layer, "RGBA")

        u = self.head_pos(t)
        self.draw_axes(t)
        self.draw_legend(t)
        self.draw_xlabels(t, max(u, 0))
        self.draw_top(t, self.bg)
        self.draw_bottom(t, self.bg)
        self.draw_markers(t, self.bg)
        self.draw_callouts(t)
        self.draw_signal_panel(t)
        self.draw_signal_chips(t, self.bg)
        self.draw_header(t)
        self.draw_header_right(t)
        self.draw_footer(t)

        out = Image.alpha_composite(self.bg.convert("RGBA"), self.txt_layer).convert("RGB")
        return out.resize((W, H), Image.LANCZOS)

    def render(self, fi):
        t = fi / FPS
        if self.card is None or t < self.ZOOM_AT:
            # 전체 홀드 구간(모든 펄스가 끝난 뒤)은 같은 화면이라 한 번만 그려 재사용
            if self.card is not None and t >= self.ANIM_END + 1.3:
                if self._hold_frame is None:
                    self._hold_frame = self._render_full(fi)
                return self._hold_frame
            return self._render_full(fi)

        # 클로즈업 기준 프레임(전체 홀드 끝 무렵의 완성 차트) 한 번만 그린다
        if self._closeup_base is None:
            self._closeup_base = self._render_full(int(round(self.ZOOM_AT * FPS)))

        # 마지막 6초 정지 프레임은 한 번 만들어 재사용한다
        if t >= self.ZOOM_END - 1e-9:
            if self._closeup_final is None:
                self._closeup_final = self._compose_closeup(self._closeup_base,
                                                            TINT_MAX, 1.0, 1.0)
            return self._closeup_final

        raw = self.zoom_raw(t)
        tint_a = TINT_MAX * ease_in_out(raw)
        scale = 0.85 + 0.15 * ease_out(raw)
        card_a = ease_out(min(1.0, raw / 0.70))
        return self._compose_closeup(self._closeup_base, tint_a, card_a, scale)

    # ── 출력 ──
    def render_mp4(self, out_path: Path):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["ffmpeg", "-y", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
               "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
               "-crf", "19", "-preset", "slow", "-movflags", "+faststart",
               "-r", str(FPS), str(out_path)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        try:
            for fi in range(self.NF):
                proc.stdin.write(self.render(fi).tobytes())
                if fi % 60 == 0:
                    print(f"  frame {fi}/{self.NF}", flush=True)
            proc.stdin.close()
        finally:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
            rc = proc.wait()
        if rc != 0:
            raise SystemExit(f"ffmpeg 실패 (exit {rc})")
        return out_path

    def render_stills(self, out_dir: Path, times=None):
        out_dir.mkdir(parents=True, exist_ok=True)
        times = times or [1.2, self.ANIM_END - 0.2, self.ZOOM_AT + 0.30,
                          self.ZOOM_END + 0.30, self.DUR - 0.15]
        paths = []
        for t in times:
            p = out_dir / f"still_{t:04.1f}.png"
            self.render(int(round(t * FPS))).save(p)
            paths.append(p)
            print("still", t, p)
        return paths

    def summary(self):
        ev = ", ".join(f"{e['kind']}@{e['date']}" for e in self.events) or "없음"
        sig = f" signals={len(self.sig_items)}" if self.sig_items else ""
        if self.card is not None:
            zc = f" closeup=card {self.card_face[0]:.0f}x{self.card_face[1]:.0f}"
        else:
            zc = " closeup=none"
        return (f"{self.code} {self.name} end={self.end} bars={self.n} "
                f"window={self.dates[0]}~{self.dates[-1]} dur={self.DUR:.1f}s "
                f"zoom@{self.ZOOM_AT:.1f}s events={ev}{sig}{zc}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="2단 지표 돌파/시그널 애니메이션 생성기")
    ap.add_argument("--code", required=True, help="종목 코드 (예: 006650)")
    ap.add_argument("--name", required=True, help="종목명 (예: 대한유화)")
    ap.add_argument("--end", required=True, help="기준일 YYYY-MM-DD (이날까지의 일봉)")
    ap.add_argument("--signals", default=None, help="스캔 시그널 JSON 문자열 또는 파일 경로 (폴백/보조)")
    ap.add_argument("--signal-list", default=None,
                    help="여러 건 신호 목록 JSON 파일: [{\"date\":\"2026-12-09\",\"name\":\"20일선 돌파\"}, ...]")
    ap.add_argument("--signal-title", default=None, help="신호 패널 제목 (기본: 지난주 매수 신호)")
    ap.add_argument("--signal-sub", default=None, help="신호 패널 부제 (기본: 12/07 ~ 12/11 · KIS 스캔)")
    ap.add_argument("--out", default=None, help="출력 mp4 경로")
    ap.add_argument("--data", default=None, help="네이버 조회 대신 사용할 일봉 JSON 파일")
    ap.add_argument("--stills", action="store_true", help="mp4 대신 확인용 스틸 PNG 생성")
    ap.add_argument("--stills-dir", default=None)
    ap.add_argument("--cache-dir", default=str(CACHE_DIR))
    ap.add_argument("--font", default=str(BOLD))
    ap.add_argument("--font-reg", default=str(REG))
    args = ap.parse_args(argv)

    rows = None
    if args.data:
        rows = json.loads(Path(args.data).read_text(encoding="utf-8"))
        rows.sort(key=lambda r: r["date"])
    else:
        rows = fetch_daily(args.code, norm_date(args.end), Path(args.cache_dir))

    items = None
    if args.signal_list:
        items = json.loads(Path(args.signal_list).read_text(encoding="utf-8"))
        items = [it for it in items if (it.get("date") or "").replace("-", "") <= norm_date(args.end)]

    video = BreakoutVideo(
        args.code, args.name, args.end, signals=args.signals, rows=rows,
        font_bold=args.font, font_reg=args.font_reg, signal_items=items,
        sig_title=args.signal_title, sig_sub=args.signal_sub,
    )
    print(video.summary())

    if args.stills:
        d = Path(args.stills_dir or f"/workspace/work/stills_{args.code}_{norm_date(args.end)}")
        video.render_stills(d)
        return

    out = Path(args.out) if args.out else (
        ROOT / "static" / "img" / "posts" / f"{video.end}-{args.code}-signal.mp4"
    )
    if not out.is_absolute():
        out = ROOT / out
    video.render_mp4(out)
    print("mp4", out, f"{out.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
