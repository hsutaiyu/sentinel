"""Friendly, group-facing Telegram message drafting.

Sentinel alerts go to a shared group, so the voice is warm, plain, and
beginner-friendly — no trader jargon. Every alert explains what happened,
what a simulated paper trade looks like, where the safety line sits, and links
straight to the chart so everyone can inspect the move in one tap.
"""

from __future__ import annotations

import html
from datetime import date
from urllib.parse import quote

from .paper import DEFAULT_ALLOCATION, PaperSummary, evaluate_trade, size_position
from .positions import Position
from .strategies import Trigger

_SETUP_LABELS = {
    "fresh_ipo": "Fresh IPO Box",
    "ipo_base": "IPO Base",
    "darvas": "Darvas Box",
    "deepseek": "DeepSeek AI",
}


def _sym(symbol: str) -> str:
    """Strip the 'EXCHANGE:' prefix and HTML-escape for Telegram (e.g. M&M -> M&amp;M)."""
    return html.escape(symbol.split(":", 1)[-1], quote=False)


def _chart_link(symbol: str) -> str:
    """Clickable TradingView chart link (no login needed)."""
    tv_symbol = symbol.strip().upper()
    if ":" not in tv_symbol:
        tv_symbol = f"NSE:{tv_symbol}"
    url = f"https://www.tradingview.com/chart/?symbol={quote(tv_symbol, safe='')}"
    return f'<a href="{url}">View chart</a>'


def _inr(x: float) -> str:
    """Format a price in rupees, dropping a redundant '.00' (₹1,850 not ₹1,850.00)."""
    sign = "-" if x < 0 else ""
    return f"{sign}₹{abs(x):,.2f}".removesuffix(".00")


def _signed_inr(x: float) -> str:
    prefix = "+" if x > 0 else ""
    return f"{prefix}{_inr(x)}"


def _signed_pct(x: float) -> str:
    return f"{x:+.1f}%"


def _fresh_tag(age_days: int | None) -> str:
    return f"Fresh IPO ({age_days}d)" if age_days is not None else "Fresh IPO"


def entry(t: Trigger, paper_allocation: float = DEFAULT_ALLOCATION) -> str:
    m = t.meta
    close = float(m["close"])
    qty = size_position(close, paper_allocation)
    cost = round(qty * close, 2)
    sym = _sym(t.symbol)
    chart = _chart_link(t.symbol)

    if t.setup == "fresh_ipo":
        stop = float(m["stop"])
        floor = float(m.get("box_bottom", stop))
        risk_pct = (stop - close) / close * 100 if close > 0 else 0.0
        risk_inr = max(0.0, (close - stop) * qty)
        tag = _fresh_tag(m.get("age_days"))
        if m.get("retest"):
            support = float(m.get("support", stop))
            return (
                f"🔁 <b>{tag} · {sym} 2nd breakout confirmed</b> · {_inr(close)}\n"
                f"<b>Why:</b> Held 1st support near {_inr(support)} and broke out on {m['vol_ratio']:.1f}× volume.\n"
                f"<b>Paper trade:</b> Buy {qty} share{'s' if qty != 1 else ''} ({_inr(cost)})\n"
                f"<b>Safety line:</b> {_inr(stop)} ({risk_pct:.1f}% · max risk {_inr(risk_inr)})\n"
                f"→ Tracking it now · {chart}"
            )
        sessions = m.get("box_sessions")
        range_note = f"{sessions}-day tight box" if sessions else "tight post-listing box"
        return (
            f"⚡ <b>{tag} · {sym} broke out</b> · {_inr(close)}\n"
            f"<b>Why:</b> Cleared its {range_note} on {m['vol_ratio']:.1f}× volume (high conviction).\n"
            f"<b>Paper trade:</b> Buy {qty} share{'s' if qty != 1 else ''} ({_inr(cost)})\n"
            f"<b>Safety line:</b> {_inr(stop)} ({risk_pct:.1f}% · max risk {_inr(risk_inr)}; box floor {_inr(floor)})\n"
            f"→ Tracking it now · {chart}"
        )

    if t.setup == "ipo_base":
        stop = float(m["stop"])
        risk_pct = (stop - close) / close * 100 if close > 0 else 0.0
        risk_inr = max(0.0, (close - stop) * qty)
        return (
            f"🚀 <b>{sym} broke out</b> · {_inr(close)}\n"
            f"<b>Why:</b> New high since it listed, on {m['vol_ratio']:.1f}× usual volume (IPO Base).\n"
            f"<b>Paper trade:</b> Buy {qty} share{'s' if qty != 1 else ''} ({_inr(cost)})\n"
            f"<b>Safety line:</b> {_inr(stop)} ({risk_pct:.1f}% · max risk {_inr(risk_inr)})\n"
            f"→ Tracking it now · {chart}"
        )

    # darvas
    stop = float(m["box_top"])
    floor = float(m["box_bottom"])
    risk_pct = (stop - close) / close * 100 if close > 0 else 0.0
    risk_inr = max(0.0, (close - stop) * qty)
    return (
        f"📦 <b>{sym} broke out</b> · {_inr(close)}\n"
        f"<b>Why:</b> Broke above its {_inr(stop)} ceiling on {m['vol_ratio']:.1f}× usual volume (Darvas Box).\n"
        f"<b>Paper trade:</b> Buy {qty} share{'s' if qty != 1 else ''} ({_inr(cost)})\n"
        f"<b>Safety line:</b> {_inr(stop)} ({risk_pct:.1f}% · max risk {_inr(risk_inr)}; wider floor {_inr(floor)})\n"
        f"→ Tracking it now · {chart}"
    )


def watch(t: Trigger) -> str:
    """Alert for a lower-probability (low-volume) fresh IPO breakout added to the watch list."""
    m = t.meta
    close = float(m["close"])
    support = float(m.get("support", m.get("pivot", close)))
    sym = _sym(t.symbol)
    chart = _chart_link(t.symbol)
    tag = _fresh_tag(m.get("age_days"))
    return (
        f"👀 <b>{tag} · {sym} on watch</b> · {_inr(close)} (lower-probability)\n"
        f"<b>Why:</b> Broke its fresh IPO box on lighter volume ({m['vol_ratio']:.1f}× avg) — not buying blindly yet.\n"
        f"<b>Plan:</b> Watching for a pullback to 1st support near {_inr(support)} and a 2nd breakout on volume.\n"
        f"→ Added to watch list · {chart}"
    )


def position_action(action: dict, paper_allocation: float = DEFAULT_ALLOCATION) -> str:
    kind = action["kind"]
    p: Position = action["position"]
    sym = _sym(p.symbol)

    if kind == "stop_raised":
        vs_entry = ""
        if p.entry_price > 0:
            lock_pct = (p.stop - p.entry_price) / p.entry_price * 100
            if lock_pct >= 0:
                vs_entry = f" · {_signed_pct(lock_pct)} locked in"
            else:
                vs_entry = f" · {lock_pct:.1f}% from entry"
        if p.setup == "darvas":
            return f"📈 <b>{sym}</b> — safety line up to {_inr(p.stop)}{vs_entry}"
        return f"📈 <b>{sym}</b> — safety line up to {_inr(p.stop)} ({p.trail_ema}-day trend{vs_entry})"

    # exit
    tr = evaluate_trade(p, allocation=paper_allocation)
    exit_px = tr.current_price if tr else (p.exit_price or p.stop)
    pnl_tail = ""
    if tr is not None:
        held = f" in {tr.days_held}d" if tr.days_held is not None else ""
        pnl_tail = f" · <b>{_signed_inr(tr.pnl_inr)} ({_signed_pct(tr.pnl_pct)})</b>{held}"

    if p.setup in ("ipo_base", "fresh_ipo") and p.exit_reason == "closed back inside base":
        return f"📉 <b>{sym}</b> — exit @ {_inr(exit_px)} (closed back below {_inr(p.base_top or exit_px)}){pnl_tail}"
    icon = "✅" if (tr is not None and tr.pnl_inr > 0) else "🛑"
    return f"{icon} <b>{sym}</b> — stopped out @ {_inr(exit_px)}{pnl_tail}"


def digest(
    day: date,
    new: int,
    raised: int,
    exited: int,
    open_count: int,
    warning: str | None = None,
    paper: PaperSummary | None = None,
    watched: int = 0,
) -> str:
    parts: list[str] = []
    if new:
        parts.append(f"{new} alert{'s' if new != 1 else ''}")
    if watched:
        parts.append(f"{watched} watch{'es' if watched != 1 else ''}")
    if raised:
        parts.append(f"{raised} safety line{'s' if raised != 1 else ''} up")
    if exited:
        parts.append(f"{exited} exit{'s' if exited != 1 else ''}")
    summary = " · ".join(parts) if parts else "nothing new"

    watching = f"Watching {open_count} stock{'s' if open_count != 1 else ''}"
    if paper is not None and (paper.open_count or paper.closed_count):
        watching += f" · Paper P&amp;L: {_signed_inr(paper.total_pnl)} ({_signed_pct(paper.total_return_pct)})"

    lines = [
        f"📊 <b>{day:%a %d %b}</b>",
        summary,
        watching,
    ]
    if warning:
        lines.append(f"⚠️ {html.escape(warning, quote=False)}")
    return "\n".join(lines)


def ai_entry(p: Position) -> str:
    sym = _sym(p.symbol)
    chart = _chart_link(p.symbol)
    cost = round(p.qty * p.entry_price, 2)
    risk_pct = (p.stop - p.entry_price) / p.entry_price * 100 if p.entry_price > 0 else 0.0
    risk_inr = max(0.0, (p.entry_price - p.stop) * p.qty)
    thesis = html.escape(p.note or "Selected after live research.", quote=False)
    return (
        f"🤖 <b>DeepSeek bought {sym}</b> · {_inr(p.entry_price)}\n"
        f"<b>Thesis:</b> {thesis}\n"
        f"<b>Paper trade:</b> Buy {p.qty} share{'s' if p.qty != 1 else ''} ({_inr(cost)})\n"
        f"<b>Safety line:</b> {_inr(p.stop)} ({risk_pct:.1f}% · max risk {_inr(risk_inr)})\n"
        f"→ AI portfolio · {chart}"
    )


def ai_position_action(action: dict, paper_allocation: float = DEFAULT_ALLOCATION) -> str:
    kind = action["kind"]
    p: Position = action["position"]
    sym = _sym(p.symbol)

    if kind == "stop_raised":
        vs_entry = ""
        if p.entry_price > 0:
            lock_pct = (p.stop - p.entry_price) / p.entry_price * 100
            vs_entry = f" · {_signed_pct(lock_pct)} locked in" if lock_pct >= 0 else f" · {lock_pct:.1f}% from entry"
        reason = action.get("reason")
        reason_tail = f" ({html.escape(reason, quote=False)})" if reason else ""
        return f"🤖📈 <b>DeepSeek · {sym}</b> — safety line up to {_inr(p.stop)}{vs_entry}{reason_tail}"

    tr = evaluate_trade(p, allocation=paper_allocation)
    exit_px = tr.current_price if tr else (p.exit_price or p.stop)
    pnl_tail = ""
    if tr is not None:
        held = f" in {tr.days_held}d" if tr.days_held is not None else ""
        pnl_tail = f" · <b>{_signed_inr(tr.pnl_inr)} ({_signed_pct(tr.pnl_pct)})</b>{held}"
    reason = html.escape(p.exit_reason or "exited", quote=False)
    icon = "🤖✅" if (tr is not None and tr.pnl_inr > 0) else "🤖🛑"
    return f"{icon} <b>DeepSeek · {sym}</b> — {reason} @ {_inr(exit_px)}{pnl_tail}"


def ai_desk_note(
    note: str,
    elapsed_seconds: float,
    tool_calls: int,
    *,
    timed_out: bool = False,
    ai_paper: PaperSummary | None = None,
) -> str:
    status = "timed out before locking trades" if timed_out else f"{tool_calls} research call{'s' if tool_calls != 1 else ''} in {elapsed_seconds:.0f}s"
    lines = [f"🤖 <b>DeepSeek Desk</b> ({status})"]
    if note:
        lines.append(html.escape(note, quote=False))
    if ai_paper is not None and (ai_paper.open_count or ai_paper.closed_count):
        lines.append(
            f"AI Portfolio: {_inr(ai_paper.equity)} ({_signed_pct(ai_paper.total_return_pct)}) · "
            f"holding {ai_paper.open_count} stock{'s' if ai_paper.open_count != 1 else ''}"
        )
    return "\n".join(lines)


def weekly_scorecard(
    day: date,
    paper: PaperSummary,
    ai_paper: PaperSummary | None = None,
) -> str:
    """Friendly Friday paper-trading report card comparing mechanical setups (and DeepSeek AI)."""
    win_str = f"{paper.win_rate_pct:.0f}% win rate" if paper.win_rate_pct is not None else "no closed trades yet"
    lines = [
        f"🏆 <b>Weekly Paper Scorecard</b> · {day:%a %d %b}",
        f"<b>Mechanical:</b> {_inr(paper.equity)} ({_signed_pct(paper.total_return_pct)} on {_inr(paper.starting_capital)})",
        f"<b>Realized:</b> {_signed_inr(paper.realized_pnl)} ({paper.closed_count} closed · {win_str})",
        f"<b>Open:</b> {_signed_inr(paper.unrealized_pnl)} ({paper.open_count} active)",
    ]

    if ai_paper is not None and (ai_paper.open_count or ai_paper.closed_count):
        ai_wr = f"{ai_paper.win_rate_pct:.0f}% wins" if ai_paper.win_rate_pct is not None else "0 closed"
        lines.append("")
        lines.append("⚔️ <b>Mechanical vs. DeepSeek AI:</b>")
        lines.append(
            f"• Mechanical: <b>{_inr(paper.equity)} ({_signed_pct(paper.total_return_pct)})</b> "
            f"· {paper.closed_count} closed · {paper.open_count} open"
        )
        lines.append(
            f"• 🤖 DeepSeek: <b>{_inr(ai_paper.equity)} ({_signed_pct(ai_paper.total_return_pct)})</b> "
            f"· {ai_paper.closed_count} closed ({ai_wr}) · {ai_paper.open_count} open"
        )

    if paper.by_setup:
        lines.append("")
        lines.append("<b>By setup:</b>")
        for key in ("fresh_ipo", "ipo_base", "darvas"):
            st = paper.by_setup.get(key)
            if not st:
                continue
            label = _SETUP_LABELS.get(key, key)
            total = st.realized_pnl + st.unrealized_pnl
            bits: list[str] = []
            if st.closed:
                wr = f"{st.win_rate_pct:.0f}% wins" if st.win_rate_pct is not None else ""
                bits.append(f"{st.closed} closed ({wr})")
            if st.open_count:
                bits.append(f"{st.open_count} open")
            detail = " · ".join(bits) if bits else "no trades"
            lines.append(f"• {label}: <b>{_signed_inr(total)}</b> ({detail})")

    if paper.open_trades:
        lines.append("")
        lines.append("<b>Open paper trades:</b>")
        for tr in paper.open_trades[:8]:
            sym = _sym(tr.symbol)
            label = _SETUP_LABELS.get(tr.setup, tr.setup)
            lines.append(
                f"• {sym} ({label}): {_inr(tr.current_price)} "
                f"({_signed_pct(tr.pnl_pct)} · stop {_inr(tr.stop)})"
            )
        if len(paper.open_trades) > 8:
            lines.append(f"• …and {len(paper.open_trades) - 8} more")

    if paper.best_closed and paper.worst_closed:
        lines.append("")
        best = paper.best_closed
        worst = paper.worst_closed
        if best.symbol == worst.symbol and paper.closed_count == 1:
            lines.append(f"<b>Closed trade:</b> {_sym(best.symbol)} ({_signed_pct(best.pnl_pct)})")
        else:
            lines.append(
                f"<b>Best:</b> {_sym(best.symbol)} ({_signed_pct(best.pnl_pct)}) · "
                f"<b>Worst:</b> {_sym(worst.symbol)} ({_signed_pct(worst.pnl_pct)})"
            )

    return "\n".join(lines)
