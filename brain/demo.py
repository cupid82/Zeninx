"""
A worked example, on invented trades, in a throwaway directory.

With an empty account every command correctly reports that it knows nothing,
which is honest and completely uninformative. This builds a journal with faults
deliberately planted in it, runs a real learning cycle over it, and shows what
comes out — so the machinery can be inspected today rather than in three weeks.

Nothing here touches the real account, the real memory file or the real rule
book. It runs entirely inside a temporary directory that is deleted on the way
out.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, reflect
from .brief import build as build_brief
from .jsonstore import write_json
from .rules import load_rulebook


BASE = datetime(2026, 6, 1, tzinfo=timezone.utc)


def _row(
    tid: str,
    day: int,
    symbol: str,
    setup: str,
    r: float,
    mfe: float,
    mae: float,
    exit_reason: str = 'target',
    target: float | None = 4500.0,
    planned_rr: float | None = 2.0,
    followed: bool = True,
) -> dict:
    opened = BASE + timedelta(days=day, hours=9)
    closed = opened + timedelta(hours=4)

    return {
        'id': tid,
        'datetime_utc': opened.isoformat().replace('+00:00', 'Z'),
        'closed_utc': closed.isoformat().replace('+00:00', 'Z'),
        'symbol': symbol,
        'timeframe': '15m',
        'direction': 'long',
        'setup_tag': setup,
        'entry_price': 4400.0,
        'exit_price': 4400.0 + r * 20,
        'stop_price': 4380.0,
        'target_price': target,
        'size': 0.01,
        'risk_currency': 20.0,
        'pnl_currency': round(r * 20, 2),
        'planned_rr': planned_rr,
        'r_multiple': r,
        'exit_reason': exit_reason,
        'followed_rules': followed,
        'mae': mae,
        'mfe': mfe,
        'note': 'demo',
        'error_tag': '',
    }


def build_journal() -> list[dict]:
    """
    Thirty-six trades with three faults planted in them.

    1. On XAUUSD the model keeps riding winners back to the stop — nine trades
       that reached 2R or better and closed at −1R.
    2. The "breakout-fade" setup simply does not work — eight trades, all bad.
    3. Everything else is fine, and has to survive the cull untouched. A system
       that flags the good trades too is not discriminating, it is just noisy.
    """
    rows: list[dict] = []
    day = 0

    for i in range(9):
        rows.append(_row(f'd{len(rows) + 1}', day, 'XAUUSD', 'trend-pullback',
                         r=-1.0, mfe=2.3, mae=-1.0, exit_reason='stop'))
        day += 2

    for i in range(8):
        rows.append(_row(f'd{len(rows) + 1}', day, 'BTCUSD', 'breakout-fade',
                         r=-1.0 if i % 4 else 0.4, mfe=0.5, mae=-1.0, exit_reason='stop'))
        day += 2

    for i in range(12):
        rows.append(_row(f'd{len(rows) + 1}', day, 'BTCUSD', 'trend-pullback',
                         r=2.0 if i % 3 else -1.0, mfe=2.2, mae=-0.3))
        day += 2

    for i in range(7):
        rows.append(_row(f'd{len(rows) + 1}', day, 'EURUSD', 'range-reject',
                         r=1.6 if i % 3 else -1.0, mfe=1.8, mae=-0.4))
        day += 2

    return rows


STRATEGY = '''---
name: trend-pullback
markets: [XAUUSD, BTCUSD]
timeframes: [15m, 1h]
setup_tags: [trend-pullback]
tags: [continuation]
---

## Idea
In an established trend, price pulling back into the 20 EMA and holding it is
the cheapest entry available — the stop is close and the trend does the work.

## Entry
- Higher highs and higher lows on the working timeframe
- Pullback touches the 20 EMA and closes back above it

## Stop
Below the swing low that produced the pullback.

## Target
The prior high, then trail.

## Invalidation
A close below the last swing low. The trend is over; stop taking pullbacks.
'''


def run() -> str:
    """Run the demo and return the report as text."""
    saved = config.PATHS

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        config.PATHS = config.Paths(
            root=root,
            account=root / 'paper-account.json',
            memory=root / 'qwen-memory.json',
            brain_dir=root / 'brain-data',
        )
        config.PATHS.ensure()

        try:
            write_json(
                config.PATHS.account,
                {
                    'version': 1,
                    'config': {'startingBalance': 2000, 'riskPct': 0.01},
                    'balance': 2000,
                    'openedAt': BASE.isoformat().replace('+00:00', 'Z'),
                    'positions': [],
                    'orders': [],
                    'journal': build_journal(),
                    'archives': [],
                },
            )
            (config.PATHS.strategies_dir / 'trend-pullback.md').write_text(
                STRATEGY, encoding='utf-8'
            )

            report = reflect.run_cycle(seed=config.SEED)
            book = load_rulebook()
            brief = build_brief('XAUUSD', '15')

            return '\n'.join(
                [
                    '',
                    '  DEMO — invented trades, temporary directory, nothing real touched.',
                    reflect.format_report(report),
                    '  ' + '─' * 58,
                    '  What the model would now be told before trading XAUUSD:',
                    '  ' + '─' * 58,
                    '',
                    brief['text'],
                    '',
                    '  ' + '─' * 58,
                    f'  {sum(1 for r in book if r.state == "active")} rules earned their way in; '
                    f'{sum(1 for r in book if r.state == "candidate")} are still being tested.',
                    '',
                    '  Every active rule below had to clear three gates: enough trades,',
                    '  a big enough difference, and a permutation test it could not have',
                    '  passed by luck.',
                    '',
                ]
            )
        finally:
            config.PATHS = saved
