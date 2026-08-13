"""
Strategies as code, so they can be replayed.

Not to be confused with `strategies.py`, which reads the markdown documents the
user writes. The two are the same idea at different stages:

    strategies.py   a document. Prose, given to the model as context, scored
                    against whatever the model tagged with its `setup_tags`.

    systems.py      an executable version of one. No prose, no judgement, no
                    model — a function that looks at bar i and returns a trade
                    or nothing, so `backtest.py` can run it ten thousand times.

`setup_tag` is what joins them, exactly as it joins a live trade to its
document. `trend_pullback` below writes `trend-pullback`, which is the first
entry in `setup_tags:` of EXAMPLE-trend-pullback.md — so a backtest of it lands
under that document in the strategy index, and the document's verdict is
computed from thousands of trades instead of the four the paper account has
managed.

Three systems rather than one, deliberately. The rule engine learns by
*comparison*: `propose_from_cohorts` finds a losing setup by measuring it
against the rest of the book, and with a single setup there is no rest of the
book and nothing can ever be concluded. Three systems with genuinely different
logic — continuation, breakout, mean-reversion — give it contrast to work with,
and one of them being bad is the point rather than a flaw.

A signal returns levels, never a size. Position sizing is the engine's job and
comes from the stop, the same rule note 22 §4 puts on the live model: the stop
comes from the chart and the size follows from it, never the other way round.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .indicators import Indicators


@dataclass
class Signal:
    """One decision, in prices. The engine turns it into a position."""

    direction: str  # 'long' | 'short'
    stop: float
    target: float
    reason: str = ''


@dataclass
class System:
    name: str
    setup_tag: str
    description: str
    #: Bars of history before the first signal can be trusted. The engine skips
    #: them rather than letting an indicator's warm-up period trade.
    warmup: int
    signal: Callable[[Indicators, int], Signal | None]

    def to_dict(self) -> dict:
        return {
            'name': self.name,
            'setup_tag': self.setup_tag,
            'description': self.description,
            'warmup': self.warmup,
        }


# ---------------------------------------------------------------------------
# 1. Trend pullback — the executable form of EXAMPLE-trend-pullback.md
# ---------------------------------------------------------------------------


def _trend_pullback(ind: Indicators, i: int) -> Signal | None:
    """
    An established trend, a pullback to the 20 EMA, and a close back through it.

    Every condition is read off bar i or earlier. The stop is the swing that
    would prove the idea wrong — `swing_low` only returns *confirmed* pivots, so
    it cannot borrow a low that had not yet formed when the order was placed.
    """
    ema20 = ind.ema(20)[i]
    ema50 = ind.ema(50)[i]
    adx, pdi, mdi = (series[i] for series in ind.adx(14))
    atr = ind.atr(14)[i]

    if None in (ema20, ema50, adx, pdi, mdi, atr) or not atr:
        return None

    # Below 20 this is a range, and the pullback is just the range moving.
    if adx < 20:
        return None

    close, low, high = ind.closes[i], ind.lows[i], ind.highs[i]

    # Long: uptrend by both EMA stack and directional movement, price dipped to
    # the 20 EMA during the bar and closed back above it.
    if ema20 > ema50 and pdi > mdi and low <= ema20 < close:
        stop = ind.swing_low(i, span=3)
        target = ind.swing_high(i, span=3)
        if stop is None or stop >= close:
            return None
        # No target above? The trend is at highs; take a measured multiple of
        # range instead of inventing a level.
        if target is None or target <= close:
            target = close + 2 * (close - stop)
        return Signal('long', stop - atr * 0.1, target, 'pullback to 20 EMA held in an uptrend')

    if ema20 < ema50 and mdi > pdi and high >= ema20 > close:
        stop = ind.swing_high(i, span=3)
        target = ind.swing_low(i, span=3)
        if stop is None or stop <= close:
            return None
        if target is None or target >= close:
            target = close - 2 * (stop - close)
        return Signal('short', stop + atr * 0.1, target, 'pullback to 20 EMA rejected in a downtrend')

    return None


# ---------------------------------------------------------------------------
# 2. Donchian breakout
# ---------------------------------------------------------------------------


def _donchian_breakout(ind: Indicators, i: int) -> Signal | None:
    """
    A close beyond the 20-bar channel, measured as the channel stood BEFORE
    this bar.

    `donchian(20)[i]` includes bar i, so comparing against it would be asking
    "is today's high the highest, including today's high" — always true on a new
    high, and a system that fires on every bar of a trend. The channel at `i-1`
    is the one that was actually on the screen when the decision was made.
    """
    if i < 1:
        return None

    high_ch, low_ch = ind.donchian(20)
    prev_high, prev_low = high_ch[i - 1], low_ch[i - 1]
    atr = ind.atr(14)[i]

    if None in (prev_high, prev_low, atr) or not atr:
        return None

    close = ind.closes[i]

    if close > prev_high:
        stop = close - 2 * atr
        return Signal('long', stop, close + 3 * atr, f'closed above the 20-bar high at {prev_high:.2f}')

    if close < prev_low:
        stop = close + 2 * atr
        return Signal('short', stop, close - 3 * atr, f'closed below the 20-bar low at {prev_low:.2f}')

    return None


# ---------------------------------------------------------------------------
# 3. RSI mean reversion
# ---------------------------------------------------------------------------


def _rsi_reversion(ind: Indicators, i: int) -> Signal | None:
    """
    Oversold inside a range, with the bar closing green — buying the bounce.

    Included partly because it is the one most likely to fail on trending crypto,
    and a rule book that has never retired anything has not been tested. If this
    loses reliably, `propose_from_cohorts` should find it and write a rule
    saying so; that outcome is a working brain, not a bad system.
    """
    rsi = ind.rsi(14)[i]
    adx = ind.adx(14)[0][i]
    atr = ind.atr(14)[i]
    ema20 = ind.ema(20)[i]

    if None in (rsi, adx, atr, ema20) or not atr:
        return None

    # A range, not a trend. Mean reversion into a strong trend is just a losing
    # trade with extra steps.
    if adx >= 20:
        return None

    close, open_, low, high = ind.closes[i], ind.opens[i], ind.lows[i], ind.highs[i]

    if rsi < 30 and close > open_:
        stop = low - 0.5 * atr
        if stop >= close:
            return None
        return Signal('long', stop, ema20 if ema20 > close else close + 1.5 * atr, f'RSI {rsi:.0f} in a range, bar closed green')

    if rsi > 70 and close < open_:
        stop = high + 0.5 * atr
        if stop <= close:
            return None
        return Signal('short', stop, ema20 if ema20 < close else close - 1.5 * atr, f'RSI {rsi:.0f} in a range, bar closed red')

    return None


# ---------------------------------------------------------------------------


SYSTEMS: dict[str, System] = {
    'trend-pullback': System(
        name='trend-pullback',
        setup_tag='trend-pullback',
        description='Established trend, pullback to the 20 EMA, close back through it. ADX above 20. '
                    'Stop at the confirmed swing, target the prior swing.',
        # 50 EMA plus ADX(14) needs 29 bars, plus room for a swing lookback.
        warmup=90,
        signal=_trend_pullback,
    ),
    'donchian-breakout': System(
        name='donchian-breakout',
        setup_tag='donchian-breakout',
        description='Close beyond the previous 20-bar channel. Stop 2 ATR back, target 3 ATR out.',
        warmup=60,
        signal=_donchian_breakout,
    ),
    'rsi-reversion': System(
        name='rsi-reversion',
        setup_tag='rsi-reversion',
        description='RSI below 30 (or above 70) inside a range, confirmed by the bar closing back the other way. '
                    'Target the 20 EMA.',
        warmup=60,
        signal=_rsi_reversion,
    ),
}


def get(name: str) -> System:
    try:
        return SYSTEMS[name]
    except KeyError:
        known = ', '.join(sorted(SYSTEMS))
        raise KeyError(f'no system called "{name}" — known systems: {known}') from None


def listing() -> list[dict]:
    return [system.to_dict() for system in SYSTEMS.values()]
