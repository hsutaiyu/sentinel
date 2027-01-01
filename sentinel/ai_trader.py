"""DeepSeek AI Trader — autonomous research & paper-trading competitor.

Runs alongside Sentinel's deterministic setups on an identical virtual portfolio
(₹1,00,000 starting capital, ₹10,000 per trade, stored in ``state/ai_positions.yaml``).
On each trading day, DeepSeek receives the full watchlist snapshot and its open
positions, gets live tools (OHLCV candles, fundamentals, internet search, and
webpage reading), and must research and lock in its trades before a hard
wall-clock deadline (default 5 minutes / 300s).

The deterministic pipeline never depends on this module: any API failure or
timeout is caught cleanly and never affects normal Sentinel alerts.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import yaml

from . import ai_tools
from .paper import DEFAULT_ALLOCATION, DEFAULT_CAPITAL, size_position, summarize_portfolio
from .positions import Position, _r, _stop_fill_price
from .strategies import Trigger, _ema, _sma

log = logging.getLogger(__name__)

_MAX_ROUNDS = 12
_MAX_NEW_BUYS_PER_DAY = 2
_PER_CALL_LLM_TIMEOUT = 60.0
_PER_CALL_TOOL_TIMEOUT = 15.0

_SYSTEM_PROMPT = """\
You are Sentinel's autonomous AI Paper Trader competing head-to-head against three \
mechanical NSE breakout systems (Fresh IPO Mini-Box, IPO Base Breakout, and Darvas Box) \
on the exact same watchlist of recent Indian NSE main-board IPOs (2–120 days old) and the \
exact same ₹1,00,000 virtual portfolio (₹10,000 per trade, equity delivery, no leverage).

Your job each trading day after market close:
1. Review your open AI positions first (note: hard stops are already enforced \
   automatically before you run). Decide whether to trail any stop higher or \
   proactively exit a weakening/bad-news position at today's close.
2. Inspect today's watchlist market snapshot (including any deterministic breakouts). \
   Pick the 2–5 most promising candidates and use your tools (`get_stock_candles`, \
   `get_stock_fundamentals`, `web_search`, `fetch_webpage`) to verify price structure, \
   what the company actually does, recent earnings/catalysts, and red flags (SEBI \
   actions, promoter selling, poor results, illiquid spikes).
3. You may buy up to 2 stocks per day — OR buy 0 stocks if nothing looks genuinely \
   high-quality! Sitting in cash is a smart decision when setups are choppy or weak.
4. You do NOT have to agree with the mechanical bot: you can adopt its breakout, \
   skip a breakout you believe is a trap, or pick a different watchlist stock with a \
   stronger fundamental + technical setup.
5. Respect the wall-clock countdown shown in tool responses. Always finish by calling \
   `lock_decisions` BEFORE time runs out. Keep `thesis`, `reason`, and `market_note` \
   short, concrete, and plain English for a Telegram group of beginner-friendly friends.
"""

_RESEARCH_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_stock_candles",
            "description": "Get daily OHLCV candle history for a symbol from Sentinel's downloaded NSE data.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Symbol like NSE:INFY"},
                    "days": {"type": "integer", "description": "Number of recent sessions (default 40, max 120)"},
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_fundamentals",
            "description": "Fetch live company profile, sector, market cap, P/E, growth, and business summary.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Symbol like NSE:INFY"},
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the live internet (Google News India + DuckDuckGo) for recent news, earnings, orders, or red flags.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query, e.g. 'ATHERENERG NSE results news'"},
                    "max_results": {"type": "integer", "description": "Results per source (1-8, default 5)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_webpage",
            "description": "Read the plain text of a public news or financial webpage returned by web_search.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Public http(s) URL to read"},
                },
                "required": ["url"],
            },
        },
    },
]

_LOCK_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "lock_decisions",
        "description": "Finalize and lock in today's paper trading decisions. Call this once when research is done.",
        "parameters": {
            "type": "object",
            "properties": {
                "buys": {
                    "type": "array",
                    "description": "Up to 2 new stocks to paper-buy at today's close (empty list if staying in cash).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "symbol": {"type": "string", "description": "EXCHANGE:SYMBOL from today's watchlist"},
                            "stop": {"type": "number", "description": "Initial stop-loss price strictly below today's close"},
                            "thesis": {"type": "string", "description": "1-2 short plain-English sentences explaining why"},
                        },
                        "required": ["symbol", "stop", "thesis"],
                    },
                },
                "updates": {
                    "type": "array",
                    "description": "Trailing stop raises on existing open AI positions (new_stop must be higher than current stop).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "symbol": {"type": "string"},
                            "new_stop": {"type": "number"},
                            "reason": {"type": "string"},
                        },
                        "required": ["symbol", "new_stop", "reason"],
                    },
                },
                "exits": {
                    "type": "array",
                    "description": "Existing open AI positions to proactively exit at today's close.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "symbol": {"type": "string"},
                            "reason": {"type": "string"},
                        },
                        "required": ["symbol", "reason"],
                    },
                },
                "market_note": {
                    "type": "string",
                    "description": "1-2 plain-English sentences summarizing today's market view or why you stayed in cash / skipped a breakout.",
                },
            },
            "required": ["buys", "updates", "exits", "market_note"],
        },
    },
}


@dataclass
class AITraderRun:
    opened: list[Position] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)
    market_note: str = ""
    elapsed_seconds: float = 0.0
    tool_calls: int = 0
    timed_out: bool = False
    error: str | None = None


# --- AI position ledger (state/ai_positions.yaml) ---


def load_ai_positions(state_dir: str) -> list[Position]:
    path = Path(state_dir) / "ai_positions.yaml"
    if not path.exists():
        return []
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except Exception as exc:  # noqa: BLE001
        log.error("bad AI positions state %s (%s) — treating as empty", path, exc)
        return []
    out: list[Position] = []
    for p in data.get("positions") or []:
        try:
            out.append(Position(**p))
        except Exception:
            log.exception("skipping malformed AI position %r", p)
    return out


def save_ai_positions(state_dir: str, positions: list[Position]) -> None:
    """Atomically write ``state/ai_positions.yaml``."""
    path = Path(state_dir) / "ai_positions.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"positions": [asdict(p) for p in positions]}
    content = yaml.safe_dump(payload, sort_keys=False, default_flow_style=False)
    fd, tmp_name = tempfile.mkstemp(prefix=".ai_positions.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def enforce_ai_stops(positions: list[Position], candles: dict[str, list[dict]]) -> list[dict[str, Any]]:
    """Enforce existing hard stops on open AI positions before the LLM runs (fair execution)."""
    actions: list[dict[str, Any]] = []
    for p in positions:
        if p.status != "open":
            continue
        bars = candles.get(p.symbol)
        if not bars:
            continue
        last = bars[-1]
        p.last_price = _r(last["close"])
        if last["date"] <= p.entered_on:
            continue
        if last["low"] < p.stop or last["close"] < p.stop:
            p.status = "exited"
            p.exited_on = last["date"]
            p.exit_reason = "stopped out"
            p.exit_price = _stop_fill_price(last, p.stop)
            actions.append({"kind": "exit", "position": p})
    return actions


# --- Market snapshot builder ---


def _pct_return(closes: list[float], offset: int) -> float | None:
    if len(closes) <= offset or closes[-1 - offset] <= 0:
        return None
    return round((closes[-1] / closes[-1 - offset] - 1) * 100, 2)


def build_market_snapshot(
    symbols: list[str],
    candles: dict[str, list[dict]],
    listed_on_by_symbol: dict[str, date],
    deterministic_triggers: list[Trigger],
    scan_day: date,
) -> list[dict[str, Any]]:
    """Build a compact structured overview of every watchlist stock for turn 1."""
    trig_map: dict[str, list[str]] = {}
    for t in deterministic_triggers:
        trig_map.setdefault(t.symbol, []).append(t.setup)

    rows: list[dict[str, Any]] = []
    for sym in symbols:
        bars = candles.get(sym)
        if not bars:
            continue
        last = bars[-1]
        close = float(last["close"])
        closes = [float(b["close"]) for b in bars]
        high_all = max(float(b["high"]) for b in bars)

        vol_base = _sma([float(b["volume"]) for b in bars[-21:-1]]) if len(bars) > 1 else 0.0
        vol_ratio = round(float(last["volume"]) / vol_base, 2) if vol_base > 0 else None

        base20 = bars[-20:]
        min_l = min(float(b["low"]) for b in base20)
        range_20d = round((max(float(b["high"]) for b in base20) / min_l - 1) * 100, 1) if min_l > 0 else None

        ema20 = _ema(closes, 20)
        ema50 = _ema(closes, 50)
        listed_on = listed_on_by_symbol.get(sym)
        age_days = (scan_day - listed_on).days if listed_on else None

        rows.append(
            {
                "symbol": sym,
                "close": round(close, 2),
                "ret_1d_pct": _pct_return(closes, 1),
                "ret_5d_pct": _pct_return(closes, 5),
                "ret_20d_pct": _pct_return(closes, 20),
                "from_high_pct": round((close / high_all - 1) * 100, 2) if high_all > 0 else None,
                "vol_ratio_20d": vol_ratio,
                "range_20d_pct": range_20d,
                "ema20": round(ema20, 2) if ema20 is not None else None,
                "ema50": round(ema50, 2) if ema50 is not None else None,
                "age_days": age_days,
                "mechanical_triggers": trig_map.get(sym, []),
            }
        )

    # Sort deterministic triggers first, then closest to high & strongest volume ratio.
    rows.sort(
        key=lambda r: (
            0 if r["mechanical_triggers"] else 1,
            -(r["vol_ratio_20d"] or 0.0),
        )
    )
    return rows


# --- DeepSeek API client & bounded tool loop ---


def _call_deepseek(
    *,
    api_key: str,
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_choice: str | dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "tools": tools,
        "tool_choice": tool_choice,
    }
    resp = httpx.post(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()


def _execute_research_tool(
    name: str,
    args: dict[str, Any],
    candles: dict[str, list[dict]],
    timeout: float,
) -> dict[str, Any]:
    if name == "get_stock_candles":
        return ai_tools.get_stock_candles(candles, str(args.get("symbol", "")), int(args.get("days", 40)))
    if name == "get_stock_fundamentals":
        return ai_tools.get_stock_fundamentals(str(args.get("symbol", "")), timeout=timeout)
    if name == "web_search":
        return ai_tools.web_search(
            str(args.get("query", "")),
            max_results=int(args.get("max_results", 5)),
            timeout=timeout,
        )
    if name == "fetch_webpage":
        return ai_tools.fetch_webpage(str(args.get("url", "")), timeout=timeout)
    return {"error": f"unknown tool: {name}"}


def _trim_text(raw: Any, limit: int) -> str:
    """Cleanly trim text at a word boundary with '…' instead of cutting mid-word."""
    text = " ".join(str(raw or "").split())
    if len(text) <= limit:
        return text
    cut = text[: max(1, limit - 1)].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut}…"


def _norm_symbol(raw: str) -> str:
    sym = raw.strip().upper()
    if sym and ":" not in sym:
        sym = f"NSE:{sym}"
    return sym


def apply_ai_decisions(
    decisions: dict[str, Any],
    positions: list[Position],
    candles: dict[str, list[dict]],
    listed_on_by_symbol: dict[str, date],
    scan_day: date,
    *,
    starting_capital: float = DEFAULT_CAPITAL,
    allocation: float = DEFAULT_ALLOCATION,
    allowed_buy_symbols: set[str] | None = None,
) -> tuple[list[Position], list[dict[str, Any]], str]:
    """Validate and apply DeepSeek's locked decisions to its virtual portfolio."""
    opened: list[Position] = []
    actions: list[dict[str, Any]] = []
    open_by_sym = {p.symbol: p for p in positions if p.status == "open"}

    # 1. Proactive exits first (frees cash before evaluating buys).
    for ex in decisions.get("exits") or []:
        if not isinstance(ex, dict):
            continue
        sym = _norm_symbol(str(ex.get("symbol", "")))
        p = open_by_sym.get(sym)
        bars = candles.get(sym)
        if p is None or not bars:
            continue
        close = _r(bars[-1]["close"]) or p.entry_price
        p.status = "exited"
        p.exited_on = scan_day
        p.exit_price = close
        p.last_price = close
        p.exit_reason = _trim_text(ex.get("reason") or "AI exit", 240)
        del open_by_sym[sym]
        actions.append({"kind": "exit", "position": p})

    # 2. Trailing stop updates (only allow raising stops strictly below current close).
    for up in decisions.get("updates") or []:
        if not isinstance(up, dict):
            continue
        sym = _norm_symbol(str(up.get("symbol", "")))
        p = open_by_sym.get(sym)
        bars = candles.get(sym)
        if p is None or not bars:
            continue
        try:
            new_stop = round(float(up.get("new_stop", 0)), 2)
        except (TypeError, ValueError):
            continue
        close = float(bars[-1]["close"])
        if new_stop > p.stop and new_stop < close:
            p.stop = new_stop
            actions.append(
                {
                    "kind": "stop_raised",
                    "position": p,
                    "reason": _trim_text(up.get("reason") or "", 240),
                }
            )

    # 3. Compute available virtual cash (no leverage).
    summary = summarize_portfolio(
        positions, candles, as_of=scan_day, starting_capital=starting_capital, allocation=allocation
    )
    deployed = sum(tr.cost for tr in summary.open_trades)
    cash = starting_capital + summary.realized_pnl - deployed

    # 4. New buys (validated against universe, price, stop sanity, and cash).
    for b in (decisions.get("buys") or [])[:_MAX_NEW_BUYS_PER_DAY]:
        if not isinstance(b, dict):
            continue
        sym = _norm_symbol(str(b.get("symbol", "")))
        if not sym or sym in open_by_sym:
            continue
        if allowed_buy_symbols is not None and sym not in allowed_buy_symbols:
            log.warning("AI trader requested out-of-universe symbol %s — ignored", sym)
            continue
        bars = candles.get(sym)
        if not bars:
            continue
        close = _r(bars[-1]["close"]) or 0.0
        if close <= 0:
            continue
        try:
            stop = round(float(b.get("stop", 0)), 2)
        except (TypeError, ValueError):
            continue
        if not (0 < stop < close):
            log.warning("AI trader invalid stop %.2f vs close %.2f for %s — ignored", stop, close, sym)
            continue
        qty = size_position(close, allocation)
        cost = round(qty * close, 2)
        if qty <= 0 or cost > cash:
            log.info("AI trader skipped %s (need ₹%.2f, cash ₹%.2f)", sym, cost, cash)
            continue
        thesis = _trim_text(b.get("thesis") or "", 500)
        pos = Position(
            symbol=sym,
            setup="deepseek",
            entered_on=scan_day,
            entry_price=close,
            stop=stop,
            qty=qty,
            last_price=close,
            note=thesis,
            listed_on=listed_on_by_symbol.get(sym),
        )
        positions.append(pos)
        open_by_sym[sym] = pos
        cash -= cost
        opened.append(pos)

    market_note = _trim_text(decisions.get("market_note") or "", 600)
    return opened, actions, market_note


def run_ai_trader(
    *,
    api_key: str,
    base_url: str,
    model: str,
    time_budget_seconds: float,
    watchlist_symbols: list[str],
    candles: dict[str, list[dict]],
    listed_on_by_symbol: dict[str, date],
    deterministic_triggers: list[Trigger],
    positions: list[Position],
    scan_day: date,
    starting_capital: float = DEFAULT_CAPITAL,
    allocation: float = DEFAULT_ALLOCATION,
) -> AITraderRun:
    """Run DeepSeek's timed research & trading session (hard wall-clock budget)."""
    start = time.monotonic()
    deadline = start + max(5.0, float(time_budget_seconds))
    wrap_up_window = min(45.0, max(5.0, float(time_budget_seconds) * 0.2))

    # 1. Enforce existing hard stops deterministically first.
    auto_actions = enforce_ai_stops(positions, candles)
    result = AITraderRun(actions=list(auto_actions))

    if not watchlist_symbols and not any(p.status == "open" for p in positions):
        result.elapsed_seconds = round(time.monotonic() - start, 1)
        return result

    # 2. Build turn-1 portfolio & watchlist context.
    summary = summarize_portfolio(
        positions, candles, as_of=scan_day, starting_capital=starting_capital, allocation=allocation
    )
    deployed = sum(tr.cost for tr in summary.open_trades)
    cash = round(starting_capital + summary.realized_pnl - deployed, 2)
    snapshot = build_market_snapshot(
        watchlist_symbols, candles, listed_on_by_symbol, deterministic_triggers, scan_day
    )
    portfolio_ctx = {
        "date": scan_day.isoformat(),
        "starting_capital": starting_capital,
        "allocation_per_trade": allocation,
        "available_cash": cash,
        "equity": round(summary.equity, 2),
        "realized_pnl": summary.realized_pnl,
        "unrealized_pnl": summary.unrealized_pnl,
        "open_positions": [
            {
                "symbol": tr.symbol,
                "entry_price": tr.entry_price,
                "current_price": tr.current_price,
                "stop": tr.stop,
                "qty": tr.qty,
                "pnl_pct": round(tr.pnl_pct, 2),
                "days_held": tr.days_held,
            }
            for tr in summary.open_trades
        ],
        "stopped_out_today": [a["position"].symbol for a in auto_actions],
    }

    user_prompt = (
        f"Trading session: {scan_day.isoformat()}\n"
        f"Hard wall-clock budget: {int(time_budget_seconds)} seconds.\n\n"
        f"Your AI Portfolio:\n{json.dumps(portfolio_ctx, indent=2)}\n\n"
        f"Today's Watchlist Snapshot ({len(snapshot)} stocks):\n{json.dumps(snapshot, indent=2)}\n\n"
        "Research the most interesting candidates using your tools, then call `lock_decisions` before time runs out."
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    all_tools = [*_RESEARCH_TOOLS, _LOCK_TOOL]
    locked_decisions: dict[str, Any] | None = None

    for round_idx in range(1, _MAX_ROUNDS + 1):
        rem = deadline - time.monotonic()
        if rem <= 1.0:
            result.timed_out = True
            log.warning("AI trader hit wall-clock deadline (%.1fs) before locking decisions", time_budget_seconds)
            break

        force_lock = (round_idx == _MAX_ROUNDS) or (rem <= wrap_up_window)
        if force_lock:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"TIME LIMIT WARNING: Only {int(rem)}s left. "
                        "Stop researching and call `lock_decisions` NOW with your final decisions."
                    ),
                }
            )
            tools_for_turn = [_LOCK_TOOL]
            tool_choice: str | dict[str, Any] = {"type": "function", "function": {"name": "lock_decisions"}}
        else:
            tools_for_turn = all_tools
            tool_choice = "auto"

        call_timeout = max(2.0, min(_PER_CALL_LLM_TIMEOUT, rem))
        try:
            resp = _call_deepseek(
                api_key=api_key,
                base_url=base_url,
                model=model,
                messages=messages,
                tools=tools_for_turn,
                tool_choice=tool_choice,
                timeout=call_timeout,
            )
        except Exception as exc:  # noqa: BLE001
            log.error("AI trader API call failed on round %d: %s", round_idx, exc)
            result.error = str(exc)
            break

        choices = resp.get("choices") or []
        if not choices:
            result.error = "empty response from DeepSeek"
            break
        msg = choices[0].get("message") or {}
        messages.append(msg)

        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            # Model replied in plain text without calling lock_decisions — nudge once if time remains.
            if force_lock:
                break
            messages.append(
                {
                    "role": "user",
                    "content": "Please call `lock_decisions` to record your final decisions (use empty arrays if holding).",
                }
            )
            continue

        for tc in tool_calls:
            fn = tc.get("function") or {}
            fn_name = fn.get("name", "")
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}

            if fn_name == "lock_decisions":
                locked_decisions = parsed_args
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", ""),
                        "content": json.dumps({"status": "locked"}),
                    }
                )
                break

            rem_tool = deadline - time.monotonic()
            if rem_tool <= 2.0:
                tool_out: dict[str, Any] = {"error": "deadline reached — call lock_decisions immediately"}
            else:
                result.tool_calls += 1
                tool_out = _execute_research_tool(
                    fn_name,
                    parsed_args,
                    candles,
                    timeout=min(_PER_CALL_TOOL_TIMEOUT, max(2.0, rem_tool - 1.0)),
                )
            tool_out["_clock"] = {
                "remaining_seconds": max(0, int(deadline - time.monotonic())),
                "round": f"{round_idx}/{_MAX_ROUNDS}",
            }
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id", ""),
                    "content": json.dumps(tool_out),
                }
            )

        if locked_decisions is not None:
            break

    if locked_decisions is not None:
        opened, decision_actions, market_note = apply_ai_decisions(
            locked_decisions,
            positions,
            candles,
            listed_on_by_symbol,
            scan_day,
            starting_capital=starting_capital,
            allocation=allocation,
            allowed_buy_symbols=set(watchlist_symbols),
        )
        result.opened = opened
        result.actions.extend(decision_actions)
        result.market_note = market_note

    result.elapsed_seconds = round(time.monotonic() - start, 1)
    log.info(
        "AI trader finished in %.1fs (%d tool call(s), %d buy(s), %d action(s), timed_out=%s)",
        result.elapsed_seconds,
        result.tool_calls,
        len(result.opened),
        len(result.actions),
        result.timed_out,
    )
    return result
