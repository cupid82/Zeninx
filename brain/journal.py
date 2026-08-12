"""
Reading the trading record out of the Node app.

This module is read-only by design. `paper-account.json` is the source of truth
for money and there is no code path in this package that opens it for writing —
a learning cycle that could corrupt the record it learns from is not worth
having.

The Node journal is trusted for facts and distrusted for shape: every field is
coerced, every missing field gets a defensible default, and a row that cannot be
made sense of is skipped rather than crashing the cycle. A brain that refuses to
run because one trade from March has a null exit reason is useless.
"""

from __future__ import annotations

from pathlib import Path

from . import config
from .jsonstore import read_json
from .models import Lesson, Trade, parse_time


def _f(value, default: float = 0.0) -> float:
    """Best-effort float."""
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _opt_f(value) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _s(value, default: str = '') -> str:
    return default if value is None else str(value)


def load_trades(path: Path | None = None) -> list[Trade]:
    """
    Every closed trade, oldest first.

    Includes the archives. A restart archives the journal rather than deleting
    it — note 23b §11 calls resetting a mistake — and the lessons in those
    trades are exactly as true as the ones in the current run.
    """
    account_path = path or config.PATHS.account
    account = read_json(account_path, default=None)

    if not account:
        return []

    rows = list(account.get('journal') or [])
    for archive in account.get('archives') or []:
        rows.extend(archive.get('journal') or [])

    trades = [trade for trade in (_to_trade(row) for row in rows) if trade]

    # Chronological, so drawdown and streaks mean what they say. Rows without a
    # readable close time sort last rather than poisoning the order.
    trades.sort(key=lambda t: (t.closed is None, t.closed))
    return trades


def _to_trade(row: dict) -> Trade | None:
    """One journal row, or None if it is too broken to use."""
    if not isinstance(row, dict):
        return None

    trade_id = _s(row.get('id')).strip()
    if not trade_id:
        return None

    risk = _f(row.get('risk_currency'))
    pnl = _f(row.get('pnl_currency'))

    # R is the unit everything downstream works in. If the row carries it, take
    # it; if not, rebuild it from the money. A trade with no risk recorded
    # cannot be expressed in R at all and is not usable evidence.
    r_multiple = _opt_f(row.get('r_multiple'))
    if r_multiple is None:
        if risk <= 0:
            return None
        r_multiple = pnl / risk

    return Trade(
        id=trade_id,
        symbol=_s(row.get('symbol'), 'UNKNOWN'),
        timeframe=_s(row.get('timeframe'), '?'),
        direction=_s(row.get('direction'), 'long'),
        setup_tag=_s(row.get('setup_tag'), 'unspecified').strip() or 'unspecified',
        opened_at=_s(row.get('datetime_utc')),
        closed_at=_s(row.get('closed_utc')),
        entry_price=_f(row.get('entry_price')),
        exit_price=_f(row.get('exit_price')),
        stop_price=_f(row.get('stop_price')),
        target_price=_opt_f(row.get('target_price')),
        r_multiple=round(r_multiple, 4),
        pnl_currency=pnl,
        risk_currency=risk,
        planned_rr=_opt_f(row.get('planned_rr')),
        exit_reason=_s(row.get('exit_reason'), 'unknown'),
        # Absent means "not flagged", which is the honest reading of a field the
        # model simply did not fill in.
        followed_rules=row.get('followed_rules') is not False,
        mae=_f(row.get('mae')),
        mfe=_f(row.get('mfe')),
        note=_s(row.get('note')),
        error_tag=_s(row.get('error_tag')),
        entry_type=_s(row.get('entry_type'), 'market'),
    )


def load_lessons(path: Path | None = None) -> list[Lesson]:
    """Everything in Qwen's memory file, newest first."""
    memory_path = path or config.PATHS.memory
    store = read_json(memory_path, default=None)

    if not store:
        return []

    lessons = []
    for row in store.get('entries') or []:
        if not isinstance(row, dict):
            continue
        text = _s(row.get('text')).strip()
        if not text:
            continue

        lessons.append(
            Lesson(
                id=_s(row.get('id')),
                kind=_s(row.get('kind'), 'observation'),
                text=text,
                at=_s(row.get('at')),
                symbol=_s(row.get('symbol')),
                source=_s(row.get('source')),
                pinned=bool(row.get('pinned')),
                outcome=_s(row.get('outcome')),
                tags=[str(t) for t in (row.get('tags') or [])],
            )
        )

    lessons.sort(key=lambda entry: parse_time(entry.at) or parse_time('1970-01-01T00:00:00Z'), reverse=True)
    return lessons


def account_snapshot(path: Path | None = None) -> dict:
    """Balance and configuration, for the header of a brief."""
    account = read_json(path or config.PATHS.account, default=None) or {}
    settings = account.get('config') or {}

    return {
        'balance': _f(account.get('balance')),
        'starting_balance': _f(settings.get('startingBalance')),
        'risk_pct': _f(settings.get('riskPct')),
        'open_positions': len(account.get('positions') or []),
        'resting_orders': len(account.get('orders') or []),
        'closed_trades': len(account.get('journal') or []),
        'opened_at': _s(account.get('openedAt')),
    }


# ---------------------------------------------------------------------------
# Grouping
# ---------------------------------------------------------------------------


def by_setup(trades: list[Trade]) -> dict[str, list[Trade]]:
    return _group(trades, lambda t: t.setup_tag)


def by_symbol(trades: list[Trade]) -> dict[str, list[Trade]]:
    return _group(trades, lambda t: t.symbol)


def by_timeframe(trades: list[Trade]) -> dict[str, list[Trade]]:
    return _group(trades, lambda t: t.timeframe)


def by_direction(trades: list[Trade]) -> dict[str, list[Trade]]:
    return _group(trades, lambda t: t.direction)


def _group(trades: list[Trade], key) -> dict[str, list[Trade]]:
    grouped: dict[str, list[Trade]] = {}
    for trade in trades:
        grouped.setdefault(key(trade), []).append(trade)
    return grouped
