#!/usr/bin/env python3
"""모의매매 성적표 페이지를 실제 state.json 데이터로 생성한다.

- 원본: /workspace/work/paper_trading/state.json (--state 로 바꿀 수 있음)
- 출력: moneyplan-blog/pages/paper-trading.md
- state.json 에 있는 수치만 사용하며, 임의의 가짜 수치는 넣지 않는다.
- state.json 이 없으면 기존 pages/paper-trading.md 를 건드리지 않고 종료한다.

    python3 scripts/sync_paper_trading.py
    python3 scripts/sync_paper_trading.py --state /path/to/state.json --out pages/paper-trading.md
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # moneyplan-blog/
WORKSPACE = ROOT.parent                                 # /workspace
DEFAULT_STATE = WORKSPACE / "work" / "paper_trading" / "state.json"
DEFAULT_OUT = ROOT / "pages" / "paper-trading.md"

CHART_TOOL = "https://moneycalai.com/chart-tool"

REASON_LABELS = {
    "tp": "익절(+15%)",
    "trail": "트레일링(고점 -5%)",
    "stop": "손절(-8%)",
    "time": "시간청산",
}
REASON_ORDER = ["tp", "trail", "stop", "time"]


# --------------------------------------------------------------------------
# 숫자·문자 포맷
# --------------------------------------------------------------------------

def esc(text) -> str:
    return html.escape(str(text), quote=True)


def md_cell(text) -> str:
    """마크다운 표 셀에 들어갈 일반 텍스트를 안전하게 다듬는다."""
    return (str(text or "")
            .replace("|", "/")
            .replace("{", "(").replace("}", ")")
            .replace("\n", " ").strip())


def link_text(name: str) -> str:
    return md_cell(name).replace("[", "(").replace("]", ")")


def stock_link(name: str, code: str) -> str:
    code = "".join(ch for ch in str(code or "") if ch.isdigit())[:6].zfill(6)
    return "[%s](%s?code=%s)" % (link_text(name), CHART_TOOL, code)


def ratio_pct(ratio: float) -> float:
    return float(ratio or 0.0) * 100.0


def pct_text(pct: float) -> str:
    """+3.73% / -8.00% / 0.00% (소수 둘째 자리 반올림 후 부호)."""
    if abs(pct) < 0.005:
        return "0.00%"
    return "%+.2f%%" % pct


def pct_kind(pct: float) -> str:
    """한국 주식 관례: 수익 빨강(up), 손해 파랑(down), 본전 neutral."""
    if abs(pct) < 0.005:
        return "neutral"
    return "up" if pct > 0 else "down"


def pct_badge(pct: float) -> str:
    return "{badge:%s:%s}" % (pct_text(pct), pct_kind(pct))


def pnl_badge(pnl: float) -> str:
    value = float(pnl or 0.0)
    if abs(value) < 0.5:
        return "{badge:0원:neutral}"
    return "{badge:%s원:%s}" % (format(round(value), "+,d"), "up" if value > 0 else "down")


def won(value: float) -> str:
    value = float(value or 0.0)
    if abs(value - round(value)) < 0.5:
        return "%s원" % format(round(value), ",")
    return "%s원" % format(value, ",.2f")


def signed_won(value: float) -> str:
    value = round(float(value or 0.0))
    if value == 0:
        return "0원"
    return "%s원" % format(value, "+,d")


def card_class(pct: float) -> str:
    if abs(pct) < 0.005:
        return " pt-flat"
    return " pt-up" if pct > 0 else " pt-down"


def fmt_asof(updated_at: str) -> str:
    raw = str(updated_at or "").replace("T", " ").strip()
    if len(raw) >= 16:
        return raw[:16]
    return raw or "-"


# --------------------------------------------------------------------------
# 페이지 생성
# --------------------------------------------------------------------------

def build_markdown(state: dict) -> str:
    params = state.get("params") or {}
    initial_cash = float(state.get("initial_cash") or params.get("initial_cash") or 0.0)
    cash = float(state.get("cash") or 0.0)
    positions = [p for p in (state.get("positions") or []) if isinstance(p, dict)]
    trades = [t for t in (state.get("trades") or []) if isinstance(t, dict)]
    equity_curve = [e for e in (state.get("equity_curve") or []) if isinstance(e, dict)]

    positions_value = sum(float(p.get("last_price") or 0.0) * float(p.get("qty") or 0)
                          for p in positions)
    total_assets = cash + positions_value
    unrealized = sum((float(p.get("last_price") or 0.0) - float(p.get("entry_price") or 0.0))
                     * float(p.get("qty") or 0) for p in positions)
    cumulative_pct = ((total_assets - initial_cash) / initial_cash * 100.0) if initial_cash else 0.0
    cumulative_won = total_assets - initial_cash
    realized = float(state.get("realized_pnl") or 0.0)

    asof = fmt_asof(state.get("updated_at") or "")
    period_start = equity_curve[0].get("date") if equity_curve else (
        min((str(t.get("entry_date") or "") for t in trades), default=""))
    period_end = state.get("last_eval_date") or (equity_curve[-1].get("date") if equity_curve else "")
    if not period_end and equity_curve:
        period_end = equity_curve[-1].get("date")

    n_trades = len(trades)
    wins = [t for t in trades if float(t.get("return_pct") or 0.0) > 0]
    losses = [t for t in trades if float(t.get("return_pct") or 0.0) < 0]
    evens = [t for t in trades if abs(float(t.get("return_pct") or 0.0)) < 1e-12]
    win_rate = (len(wins) / n_trades * 100.0) if n_trades else 0.0
    avg_ret = (sum(float(t.get("return_pct") or 0.0) for t in trades) / n_trades * 100.0) if n_trades else 0.0
    avg_win = (sum(float(t.get("return_pct") or 0.0) for t in wins) / len(wins) * 100.0) if wins else 0.0
    avg_loss = (sum(float(t.get("return_pct") or 0.0) for t in losses) / len(losses) * 100.0) if losses else 0.0

    # ---- frontmatter -----------------------------------------------------
    created = str(state.get("created_at") or "")[:10]
    updated = str(state.get("updated_at") or "")[:10] or created
    description = (
        "KIS 매수 시그널 기반 가상 모의매매 추적 기록입니다. %s 기준 총 자산 %s(누적 %s), "
        "청산 %d건 승률 %.1f%%, 보유 %d종목을 정리했습니다. 투자 권유가 아닙니다."
        % (asof, won(total_assets), pct_text(cumulative_pct), n_trades, win_rate, len(positions))
    )
    if len(description) > 158:
        description = description[:157].rstrip() + "…"
    lines: list[str] = [
        "---",
        "title: 모의매매 성적표",
        "slug: paper-trading",
        f"date: {created or updated}",
        f"updated: {updated}",
        "wide: true",
        'description: "%s"' % description.replace('"', "'"),
        "---",
        "",
    ]

    # ---- 기준일시 · 면책 ------------------------------------------------
    lines.append(
        '<div class="pt-meta">'
        '<p class="pt-asof">기준일시 <strong>%s</strong> · 모의매매 기간 <strong>%s ~ %s</strong>'
        ' · 초기 가상 자금 <strong>%s</strong></p>'
        '<p class="pt-disclaimer">KIS 매수 시그널 기반 가상 모의매매 추적 기록이며 투자 권유가 아닙니다. '
        '실제 주문은 나가지 않았고 수수료·세금은 반영하지 않았습니다.</p>'
        "</div>" % (esc(asof), esc(period_start or "-"), esc(period_end or "-"), esc(won(initial_cash)))
    )
    lines.append("")

    # ---- 핵심 성과 요약 카드 --------------------------------------------
    def card(label: str, value_html: str, value_cls: str, sub: str) -> str:
        return (
            '<div class="pt-card" role="listitem">'
            '<p class="pt-card-label">%s</p>'
            '<p class="pt-card-value%s">%s</p>'
            '<p class="pt-card-sub">%s</p>'
            "</div>" % (esc(label), value_cls, value_html, esc(sub))
        )

    cards = [
        card("총 자산", "%s<span class=\"pt-unit\">원</span>" % format(round(total_assets), ","),
             "", "초기 가상 자금 %s" % won(initial_cash)),
        card("누적 수익률", pct_text(cumulative_pct), card_class(cumulative_pct),
             "%s (초기 자금 대비)" % signed_won(cumulative_won)),
        card("현금 / 보유 평가액",
             '<span class="pt-stack"><span>현금 %s</span><span>평가 %s</span></span>' % (
                 esc(won(cash)), esc(won(positions_value))),
             " pt-card-value-stack", "평가 손익 %s" % signed_won(unrealized)),
        card("실현 손익", signed_won(realized),
             card_class(realized), "청산 %d건 합계 · 수수료·세금 미반영" % n_trades),
        card("청산 승률", "%.1f%%" % win_rate, "",
             "청산 %d건 · %d승 %d패 %d본전" % (n_trades, len(wins), len(losses), len(evens))),
        card("보유 종목", "%d종목" % len(positions), "",
             "동시 보유 최대 %s종목" % params.get("max_positions", "-")),
    ]
    lines.append('<div class="pt-cards" role="list">%s</div>' % "".join(cards))
    lines.append("")

    if trades:
        best = max(trades, key=lambda t: float(t.get("return_pct") or 0.0))
        worst = min(trades, key=lambda t: float(t.get("return_pct") or 0.0))
        lines.append(
            '<p class="pt-note">청산 %d건 평균 수익률 <strong>%s</strong> · 평균 이익 <strong>%s</strong>'
            ' · 평균 손실 <strong>%s</strong> · 최고 수익 <strong>%s %s</strong>'
            ' · 최대 손실 <strong>%s %s</strong></p>' % (
                n_trades,
                esc(pct_text(avg_ret)),
                esc(pct_text(avg_win)),
                esc(pct_text(avg_loss)),
                esc(md_cell(best.get("name"))), esc(pct_text(ratio_pct(best.get("return_pct")))),
                esc(md_cell(worst.get("name"))), esc(pct_text(ratio_pct(worst.get("return_pct")))),
            )
        )
        lines.append("")

    # ---- 청산 사유별 요약 ------------------------------------------------
    lines.append("## 청산 사유별 요약")
    lines.append("")
    lines.append("| 청산 사유 | 건수 | 평균 수익률 | 손익 합계 |")
    lines.append("| --- | ---: | ---: | ---: |")
    groups: dict[str, list] = defaultdict(list)
    for t in trades:
        groups[str(t.get("reason_code") or "기타")].append(t)
    ordered_codes = [c for c in REASON_ORDER if c in groups] + sorted(
        c for c in groups if c not in REASON_ORDER)
    for code in ordered_codes:
        group = groups[code]
        g_avg = sum(float(t.get("return_pct") or 0.0) for t in group) / len(group) * 100.0
        g_pnl = sum(float(t.get("pnl") or 0.0) for t in group)
        lines.append("| %s | %d건 | %s | %s |" % (
            esc(REASON_LABELS.get(code, code)), len(group), pct_badge(g_avg), pnl_badge(g_pnl)))
    lines.append("| **합계** | **%d건** | %s | %s |" % (n_trades, pct_badge(avg_ret), pnl_badge(realized)))
    lines.append("")
    lines.append("익절·트레일링·손절·시간청산은 추적기에 설정된 매매 규칙의 `reason_code` 기준으로 묶었습니다. "
                 "손익 합계는 각 청산 거래의 실현 손익을 더한 값입니다.")
    lines.append("")

    # ---- 현재 보유 종목 --------------------------------------------------
    lines.append("## 현재 보유 종목 (%d종목)" % len(positions))
    lines.append("")
    if positions:
        lines.append("| 종목 | 매수일 | 매수가 | 현재가 | 수익률 | 보유일 | 신호 |")
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: |")
        ranked = sorted(
            positions,
            key=lambda p: ((float(p.get("last_price") or 0.0) / float(p.get("entry_price") or 1.0) - 1.0),
                           str(p.get("entry_date") or ""), str(p.get("code") or "")),
            reverse=True)
        for p in ranked:
            entry_p = float(p.get("entry_price") or 0.0)
            last_p = float(p.get("last_price") or 0.0)
            ret = ((last_p - entry_p) / entry_p * 100.0) if entry_p else 0.0
            lines.append("| %s | %s | %s | %s | %s | %s일 | %s건 |" % (
                stock_link(p.get("name") or p.get("code") or "", p.get("code") or ""),
                esc(str(p.get("entry_date") or "-")),
                f"{entry_p:,.0f}",
                f"{last_p:,.0f}",
                pct_badge(ret),
                esc(str(p.get("hold_bars", 0))),
                esc(str(p.get("signal_count", 0))),
            ))
        lines.append("")
        lines.append("종목명을 누르면 머니캘 차트분석기(`moneycalai.com/chart-tool?code=종목코드`)에서 "
                     "해당 종목의 일봉 차트와 프라이스 액션 분석을 바로 볼 수 있습니다.")
    else:
        lines.append("현재 보유 중인 모의매매 종목이 없습니다.")
    lines.append("")

    # ---- 최근 청산 종목 --------------------------------------------------
    lines.append("## 최근 청산 종목 (%d건)" % n_trades)
    lines.append("")
    if trades:
        lines.append("| 종목 | 청산일 | 매수일 | 매수가 | 매도가 | 수익률 | 손익 | 청산 사유 |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | --- |")
        closed = sorted(
            trades,
            key=lambda t: (str(t.get("exit_date") or ""), str(t.get("entry_date") or ""),
                           str(t.get("code") or "")),
            reverse=True)
        for t in closed:
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                stock_link(t.get("name") or t.get("code") or "", t.get("code") or ""),
                esc(str(t.get("exit_date") or "-")),
                esc(str(t.get("entry_date") or "-")),
                f"{float(t.get('entry_price') or 0.0):,.0f}",
                f"{float(t.get('exit_price') or 0.0):,.0f}",
                pct_badge(ratio_pct(t.get("return_pct"))),
                pnl_badge(float(t.get("pnl") or 0.0)),
                esc(md_cell(t.get("reason") or "")),
            ))
    else:
        lines.append("아직 청산된 모의매매 거래가 없습니다.")
    lines.append("")

    # ---- 매매 규칙 -------------------------------------------------------
    min_signals = params.get("min_signals", "-")
    max_new = params.get("max_new_per_day", "-")
    max_pos = params.get("max_positions", "-")
    buy_amount = float(params.get("buy_amount") or 0.0)
    stop_loss = float(params.get("stop_loss") or 0.0) * 100.0
    take_profit = float(params.get("take_profit") or 0.0) * 100.0
    trail = float(params.get("trail_from_peak") or 0.0) * 100.0
    max_hold = params.get("max_hold_days", "-")
    fee_rate = float(params.get("fee_rate") or 0.0)

    lines.append("## 매매 규칙")
    lines.append("")
    lines.append("| 규칙 | 값 |")
    lines.append("| --- | --- |")
    lines.append("| 진입 시점 | 신호 발생일 종가 |")
    lines.append("| 진입 조건 | 당일 매수 신호 %s건 이상 |" % esc(min_signals))
    lines.append("| 종목 선정 | 신호 많은 순 · 하루 최대 %s종목 · 동시 보유 최대 %s종목 |"
                 % (esc(max_new), esc(max_pos)))
    lines.append("| 종목당 매수 금액 | %s (정수 주수) |" % esc(won(buy_amount)))
    lines.append("| 손절 | %+.0f%% (장중 저가 도달 시, 갭하락은 시가) |" % stop_loss)
    lines.append("| 익절 | %+.0f%% (장중 고가 도달 시, 갭상승은 시가) |" % take_profit)
    lines.append("| 트레일링 | 고점 대비 %+.0f%% (수익 상태일 때만) |" % trail)
    lines.append("| 시간청산 | 매수일 포함 %s거래일 경과 시 종가 |" % esc(max_hold))
    lines.append("| 수수료·세금 | %s |" % ("미반영" if fee_rate == 0 else "%.2f%% 반영" % (fee_rate * 100.0)))
    lines.append("")
    lines.append("이 성적표는 KIS 매수 시그널 기반 가상 모의매매 추적기의 실제 기록만으로 자동 생성됩니다. "
                 "투자 권유가 아니며, 실제 매매의 수익을 보장하지 않습니다. "
                 "궁금한 종목은 [머니캘 차트분석기](https://moneycalai.com/chart-tool)에서 바로 확인해 보세요.")
    lines.append("")

    return "\n".join(lines)


def sync(state_path: Path | str = DEFAULT_STATE, out_path: Path | str = DEFAULT_OUT) -> bool:
    """state.json → pages/paper-trading.md. 내용이 바뀌었으면 True."""
    state_path = Path(state_path)
    out_path = Path(out_path)
    if not state_path.exists():
        raise FileNotFoundError("모의매매 상태 파일이 없습니다: %s" % state_path)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    content = build_markdown(state)
    if out_path.exists() and out_path.read_text(encoding="utf-8") == content:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="모의매매 성적표 페이지 생성")
    parser.add_argument("--state", default=str(DEFAULT_STATE), help="state.json 경로")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="출력 마크다운 경로")
    args = parser.parse_args()
    try:
        changed = sync(args.state, args.out)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1
    print("갱신됨: %s" % args.out if changed else "변경 없음: %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
