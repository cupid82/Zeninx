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

from . import patterns
from .indicators import Indicators


@dataclass
class Signal:
    """One decision, in prices. The engine turns it into a position."""

    direction: str  # 'long' | 'short'
    stop: float
    target: float
    reason: str = ''


#: A stop closer to entry than this is inside normal noise, and the live paper
#: account refuses the trade outright — note 22 §4, the same rule that produces
#: "REFUSED trade: stop is 0.24 x ATR from entry" in Auto mode.
#:
#: Enforcing it here is not tuning. A backtest that takes trades the engine
#: would have rejected is measuring a system that cannot exist, and it measures
#: it badly: on a 0.1 ATR stop the spread and slippage are several R on their
#: own, so those rows report the cost model rather than the idea. Replay has to
#: refuse what the account refuses or the two are not the same system.
MIN_STOP_ATR = 0.5


def _risk_gated(signal_fn: Callable[[Indicators, int], 'Signal | None']):
    """Wrap a signal function so it can never return a trade the engine would refuse."""

    def gated(ind: Indicators, i: int) -> 'Signal | None':
        signal = signal_fn(ind, i)
        if signal is None:
            return None

        atr = ind.atr(14)[i]
        if not atr:
            return None

        distance = abs(ind.closes[i] - signal.stop)
        if distance < MIN_STOP_ATR * atr:
            return None

        return signal

    gated.__name__ = getattr(signal_fn, '__name__', 'gated')
    gated.__doc__ = signal_fn.__doc__
    return gated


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
# The vault strategies
#
# Everything below is one of the documents in `brain-data/strategies/`, made
# executable. `setup_tag` is the first entry in that document's `setup_tags:`,
# which is what lands a backtest of it under the right document in the strategy
# index — so a method the paper account has traded four times gets its verdict
# computed from thousands of replayed trades instead.
#
# The shapes come from `patterns.py`; nothing here re-derives what an order
# block is.
#
# ONE MODELLING COMPROMISE, stated once and true of all of them. The engine
# fills a signal at the open of the next bar, as a market order. Several of
# these methods specify a resting limit inside a level — IOFED's one tick
# above the gap boundary is the clearest case, and its whole point is the fill
# you get rather than the direction you picked. Replayed here they enter a bar
# later and at the market, which is strictly the more pessimistic assumption
# and is not the same trade. Read their backtests as "was the idea right",
# never as "this is what the entry drill returns".
#
# WHAT IS NOT HERE. Absorption and the low volume node setups need the
# aggressor side of every print; the opening-range, first-presentation,
# power-three and macro-window strategies need an RTH session clock and a
# settlement price, and this package replays crypto, forex and futures from one
# candle array with no calendar. Coding them from candles would produce
# something that runs and means nothing.
# ---------------------------------------------------------------------------


def _sweep_reversal(ind: Indicators, i: int) -> Signal | None:
    """
    A pool taken, rejected, and a shift in structure behind it.

    The AwakeFX method in order, and the order is the method: sweep, fail,
    displacement, market structure shift. Every one of those is a gate — the
    source deletes the idea outright if price continues after the sweep,
    because that is a breakout and this is the trade that fades one.
    """
    swept = patterns.sweep(ind, i)
    if swept is None:
        return None

    moved = patterns.displacement(ind, i)
    if moved is None:
        return None

    shift = patterns.structure_shift(ind, i)
    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]

    # A high was swept: the trade is short, and the displaced move must be down.
    if swept.side == 'buy' and moved.direction == 'down' and shift == 'bearish-mss':
        stop = swept.level + 0.1 * atr
        if stop <= close:
            return None
        # 2R is the source's standing objective, and it treats the -50 fib
        # extension as the same thing.
        return Signal('short', stop, close - 2 * (stop - close), f'swept {swept.level:.2f} and shifted lower')

    if swept.side == 'sell' and moved.direction == 'up' and shift == 'bullish-mss':
        stop = swept.level - 0.1 * atr
        if stop >= close:
            return None
        return Signal('long', stop, close + 2 * (close - stop), f'swept {swept.level:.2f} and shifted higher')

    return None


def _order_block_continuation(ind: Indicators, i: int) -> Signal | None:
    """
    The second trade: a fresh break of structure with the trend, and the block it left.

    Deliberately requires a BOS rather than an MSS. Same event, opposite
    meaning — with the trend it is continuation, against it is reversal — and
    taking this one on an MSS would be entering a reversal in the direction that
    just got reversed.
    """
    shift = patterns.structure_shift(ind, i)
    if shift not in ('bullish-bos', 'bearish-bos'):
        return None

    moved = patterns.displacement(ind, i)
    if moved is None:
        return None

    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]
    direction = 'bullish' if shift == 'bullish-bos' else 'bearish'
    block = patterns.order_block(ind, i, direction)
    if block is None:
        return None

    if direction == 'bullish' and moved.direction == 'up':
        # Stop below the block's body, which is the anchor the source names for
        # this entry — not below the wick.
        stop = block.low - 0.1 * atr
        if stop >= close:
            return None
        target = ind.swing_high(i, span=3)
        if target is None or target <= close:
            target = close + 2 * (close - stop)
        return Signal('long', stop, target, f'BOS higher, order block {block.low:.2f}-{block.high:.2f}')

    if direction == 'bearish' and moved.direction == 'down':
        stop = block.high + 0.1 * atr
        if stop <= close:
            return None
        target = ind.swing_low(i, span=3)
        if target is None or target >= close:
            target = close - 2 * (stop - close)
        return Signal('short', stop, target, f'BOS lower, order block {block.low:.2f}-{block.high:.2f}')

    return None


def _turtle_soup(ind: Indicators, i: int) -> Signal | None:
    """
    Selling above an old high, buying below an old low — with the bodies through it.

    The body requirement is the one that separates this from a wick sweep and it
    is stated flatly: a wick into a level is not a turn, only bodies change the
    narrative. So somewhere in the pierce the candle had to *close* beyond the
    level, and price has to have come back.

    Targets use the quadrant projection: one quarter of the working range
    beyond the pool being traded for. The source is candid that it will not
    catch the extreme, which is the point of it.
    """
    swept = patterns.sweep(ind, i)
    if swept is None:
        return None

    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]
    window = range(max(0, i - patterns.SWEEP_REENTRY_BARS), i + 1)

    if swept.side == 'buy':
        # Bodies had to pierce, not just wicks.
        if not any(ind.closes[j] > swept.level for j in window):
            return None
        stop = swept.level + 0.1 * atr
        if stop <= close:
            return None
        low = ind.swing_low(i, span=3)
        if low is None or low >= close:
            return None
        target = low - 0.25 * (swept.level - low)
        return Signal('short', stop, target, f'bodies pierced {swept.level:.2f}, quadrant target')

    if not any(ind.closes[j] < swept.level for j in window):
        return None
    stop = swept.level - 0.1 * atr
    if stop >= close:
        return None
    high = ind.swing_high(i, span=3)
    if high is None or high <= close:
        return None
    target = high + 0.25 * (high - swept.level)
    return Signal('long', stop, target, f'bodies pierced {swept.level:.2f}, quadrant target')


def _immediate_rebalance(ind: Indicators, i: int) -> Signal | None:
    """
    An oversized candle rebalanced by the very next one — a continuation read.

    The validity window is the whole rule: bar i-1 is the oversized candle and
    bar i must be the one that returns to its origin. Anything later is a
    different event and does not carry the meaning.

    Not a reversal, however much the shape resembles one in the candlestick
    literature. When you are bearish, this is exactly what you want to see.
    """
    signal = patterns.immediate_rebalance(ind, i)
    if signal is None:
        return None

    atr = ind.atr(14)[i]
    if not atr:
        return None

    big = i - 1
    close = ind.closes[i]

    if signal == 'bearish':
        stop = ind.highs[big] + 0.1 * atr
        if stop <= close:
            return None
        return Signal('short', stop, close - 2 * (stop - close), 'oversized down candle rebalanced')

    stop = ind.lows[big] - 0.1 * atr
    if stop >= close:
        return None
    return Signal('long', stop, close + 2 * (close - stop), 'oversized up candle rebalanced')


def _iofed_gap(ind: Indicators, i: int) -> Signal | None:
    """
    A gap left by displacement out of a swept range — the breakaway gap — traded on the retest.

    The gate is what kind of gap it is, not that a gap exists. The sequence that
    makes one worth entering is: price consolidates, a stop hunt sweeps the
    range, price displaces out, and the gap forms on that displacement. Without
    the sweep behind it this is an ordinary gap and the method says explicitly
    that you are then not looking at this entry at all.

    See the module note on fills: the real drill rests a limit one tick inside
    the boundary and this enters at the market a bar later.
    """
    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]

    # The sweep that created it, somewhere in the recent past.
    swept = None
    for back in range(1, 12):
        swept = patterns.sweep(ind, i - back)
        if swept is not None:
            break
    if swept is None:
        return None

    direction = 'long' if swept.side == 'sell' else 'short'
    kind = 'bisi' if direction == 'long' else 'sibi'

    gaps = patterns.open_gaps(ind, i, lookback=12, kind=kind)
    if not gaps:
        return None
    gap = gaps[0]

    # Price has to be trading into the gap now, not merely have left one behind.
    if not gap.contains(ind.lows[i] if direction == 'long' else ind.highs[i]):
        return None

    if direction == 'long':
        stop = gap.low - 0.1 * atr
        if stop >= close:
            return None
        return Signal('long', stop, close + 2 * (close - stop), f'breakaway gap {gap.low:.2f}-{gap.high:.2f}')

    stop = gap.high + 0.1 * atr
    if stop <= close:
        return None
    return Signal('short', stop, close - 2 * (stop - close), f'breakaway gap {gap.low:.2f}-{gap.high:.2f}')


def _fvg_choch(ind: Indicators, i: int) -> Signal | None:
    """
    Price returns to a gap and *closes* back through it.

    The close is the entire filter. A wick into the gap is noise; a close
    through it is the change of character, and the source's own if-then chain
    puts it as step three of four for exactly that reason.
    """
    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]

    for gap in patterns.open_gaps(ind, i - 1, lookback=40):
        # Bullish: price traded down into the gap and this bar closed above it.
        if gap.kind == 'bisi' and ind.lows[i] <= gap.high and close > gap.high:
            stop = gap.low - 0.1 * atr
            if stop >= close:
                continue
            target = patterns.relative_equal_highs(ind, i) or ind.swing_high(i, span=3)
            if target is None or target <= close:
                target = close + 2 * (close - stop)
            return Signal('long', stop, target, f'closed back above gap {gap.low:.2f}-{gap.high:.2f}')

        if gap.kind == 'sibi' and ind.highs[i] >= gap.low and close < gap.low:
            stop = gap.high + 0.1 * atr
            if stop <= close:
                continue
            target = patterns.relative_equal_lows(ind, i) or ind.swing_low(i, span=3)
            if target is None or target >= close:
                target = close - 2 * (stop - close)
            return Signal('short', stop, target, f'closed back below gap {gap.low:.2f}-{gap.high:.2f}')

    return None


def _vwap_discovery(ind: Indicators, i: int) -> Signal | None:
    """
    Acceptance outside value, then a pullback to the band that the body holds.

    The condition is established before the setup is looked at, which is the
    discipline the whole VWAP note is built on: touching a band is not a signal,
    the band is only an entry location once you already know what kind of day it
    is. A 2:1 in the wrong condition is still a bad trade.
    """
    state = patterns.condition(ind, i - 1)
    if state not in ('discovery_up', 'discovery_down'):
        return None

    bands = patterns.vwap_bands(ind, i)
    atr = ind.atr(14)[i]
    if bands is None or not atr:
        return None

    lower, _, upper = bands
    close, low, high = ind.closes[i], ind.lows[i], ind.highs[i]

    # Wicked below the band, body held above it.
    if state == 'discovery_up' and low <= upper < close:
        stop = low - 0.1 * atr
        if stop >= close:
            return None
        prior = ind.swing_high(i, span=3)
        target = prior if prior and prior > close else close + 3 * (close - stop)
        return Signal('long', stop, target, 'pullback to the upper band held')

    if state == 'discovery_down' and high >= lower > close:
        stop = high + 0.1 * atr
        if stop <= close:
            return None
        prior = ind.swing_low(i, span=3)
        target = prior if prior and prior < close else close - 3 * (stop - close)
        return Signal('short', stop, target, 'pullback to the lower band held')

    return None


def _vwap_fade(ind: Indicators, i: int) -> Signal | None:
    """
    A balanced day, a band probed and refused, and the trade back to VWAP.

    Only valid once the day is established as balanced — taking this in a
    discovery condition is the way to be run over by the trend you are fading.
    """
    if patterns.condition(ind, i - 1) != 'balanced':
        return None

    refused = patterns.rejection(ind, i)
    if refused is None:
        return None

    bands = patterns.vwap_bands(ind, i)
    atr = ind.atr(14)[i]
    if bands is None or not atr:
        return None

    _, vwap, _ = bands
    close = ind.closes[i]
    probe = i - 1

    if refused == 'upper':
        stop = ind.highs[probe] + 0.1 * atr
        if stop <= close or vwap >= close:
            return None
        return Signal('short', stop, vwap, 'upper band rejected in balance')

    stop = ind.lows[probe] - 0.1 * atr
    if stop >= close or vwap <= close:
        return None
    return Signal('long', stop, vwap, 'lower band rejected in balance')


def _vwap_return(ind: Indicators, i: int) -> Signal | None:
    """
    A discovery move exhausts and price breaks back inside value; the draw is VWAP.

    The source's most honest section walks this setup losing once and working on
    the second attempt with the condition unchanged — "a good trade that lost,
    not a bad trade". The engine takes one position at a time and cannot express
    that re-entry, so a backtest of this understates it by exactly the attempts
    it skips.
    """
    state = patterns.condition(ind, i - 1)
    if state not in ('discovery_up', 'discovery_down'):
        return None

    bands = patterns.vwap_bands(ind, i)
    atr = ind.atr(14)[i]
    if bands is None or not atr:
        return None

    lower, vwap, upper = bands
    close = ind.closes[i]

    # Was outside, is now back inside.
    if state == 'discovery_down' and close > lower and ind.closes[i - 1] <= lower:
        stop = min(ind.lows[i - 1], ind.lows[i]) - 0.1 * atr
        if stop >= close or vwap <= close:
            return None
        return Signal('long', stop, vwap, 'broke back inside value from below')

    if state == 'discovery_up' and close < upper and ind.closes[i - 1] >= upper:
        stop = max(ind.highs[i - 1], ind.highs[i]) + 0.1 * atr
        if stop <= close or vwap >= close:
            return None
        return Signal('short', stop, vwap, 'broke back inside value from above')

    return None


def _valid_pullback(ind: Indicators, i: int) -> Signal | None:
    """
    A pullback that actually swept the prior candle, into the block it created.

    The validity test is mechanical and has nothing to do with candle colour:
    in an uptrend the pullback must break **below the low of the previous
    candle**. A pause of three red candles that never takes that low is not a
    pullback, and the zone it appears to leave is not a zone.
    """
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    atr = ind.atr(14)[i]
    if fast is None or slow is None or not atr or i < 2:
        return None

    close = ind.closes[i]

    if fast > slow:
        # Some recent bar took out the prior bar's low, and this bar closed back up.
        took = any(ind.lows[j] < ind.lows[j - 1] for j in range(max(1, i - 2), i + 1))
        if not took or close <= ind.opens[i]:
            return None
        block = patterns.order_block(ind, i, 'bullish')
        if block is None:
            return None
        stop = block.low - 0.1 * atr
        if stop >= close:
            return None
        target = ind.swing_high(i, span=3)
        if target is None or target <= close:
            target = close + 2 * (close - stop)
        return Signal('long', stop, target, 'valid pullback swept the prior low')

    took = any(ind.highs[j] > ind.highs[j - 1] for j in range(max(1, i - 2), i + 1))
    if not took or close >= ind.opens[i]:
        return None
    block = patterns.order_block(ind, i, 'bearish')
    if block is None:
        return None
    stop = block.high + 0.1 * atr
    if stop <= close:
        return None
    target = ind.swing_low(i, span=3)
    if target is None or target >= close:
        target = close - 2 * (stop - close)
    return Signal('short', stop, target, 'valid pullback swept the prior high')


# ---------------------------------------------------------------------------


SYSTEMS: dict[str, System] = {
    'trend-pullback': System(
        name='trend-pullback',
        setup_tag='trend-pullback',
        description='Established trend, pullback to the 20 EMA, close back through it. ADX above 20. '
                    'Stop at the confirmed swing, target the prior swing.',
        # 50 EMA plus ADX(14) needs 29 bars, plus room for a swing lookback.
        warmup=90,
        signal=_risk_gated(_trend_pullback),
    ),
    'donchian-breakout': System(
        name='donchian-breakout',
        setup_tag='donchian-breakout',
        description='Close beyond the previous 20-bar channel. Stop 2 ATR back, target 3 ATR out.',
        warmup=60,
        signal=_risk_gated(_donchian_breakout),
    ),
    'rsi-reversion': System(
        name='rsi-reversion',
        setup_tag='rsi-reversion',
        description='RSI below 30 (or above 70) inside a range, confirmed by the bar closing back the other way. '
                    'Target the 20 EMA.',
        warmup=60,
        signal=_risk_gated(_rsi_reversion),
    ),
    # -- the vault strategies -------------------------------------------------
    'sweep-reversal': System(
        name='sweep-reversal',
        setup_tag='sweep-reversal',
        description='A pool swept and rejected, a displaced move back into the range, and a market '
                    'structure shift behind it. Stop past the sweep, target 2R.',
        warmup=120,
        signal=_risk_gated(_sweep_reversal),
    ),
    'ob-continuation': System(
        name='ob-continuation',
        setup_tag='ob-continuation',
        description='A break of structure WITH the trend, displaced, entered at the order block it left. '
                    'Stop below the block body, target the prior swing.',
        warmup=120,
        signal=_risk_gated(_order_block_continuation),
    ),
    'turtle-soup': System(
        name='turtle-soup',
        setup_tag='turtle-soup',
        description='Selling above an old high or buying below an old low, with the BODIES through the '
                    'level rather than the wicks. Quadrant-projection target.',
        warmup=120,
        signal=_risk_gated(_turtle_soup),
    ),
    'immediate-rebalance': System(
        name='immediate-rebalance',
        setup_tag='immediate-rebalance',
        description='An oversized candle whose very next candle trades back to its origin. A continuation '
                    'read, not a reversal. Stop past the big candle, target 2R.',
        warmup=60,
        signal=_risk_gated(_immediate_rebalance),
    ),
    'iofed': System(
        name='iofed',
        setup_tag='iofed',
        description='A gap left by displacement out of a swept range — the breakaway gap — traded on the '
                    'retest. Stop past the far boundary, target 2R.',
        warmup=120,
        signal=_risk_gated(_iofed_gap),
    ),
    'fvg-choch': System(
        name='fvg-choch',
        setup_tag='fvg-choch',
        description='Price returns to an unfilled gap and CLOSES back through it. Stop past the gap, '
                    'target the nearest pool of relative equals.',
        warmup=90,
        signal=_risk_gated(_fvg_choch),
    ),
    'vwap-discovery': System(
        name='vwap-discovery',
        setup_tag='vwap-discovery',
        description='Acceptance outside the value area, then a pullback the band body-holds. Condition '
                    'established before the setup is looked at.',
        warmup=150,
        signal=_risk_gated(_vwap_discovery),
    ),
    'vwap-fade': System(
        name='vwap-fade',
        setup_tag='vwap-fade',
        description='A balanced day, a band wicked and refused with the body back inside. Target VWAP.',
        warmup=150,
        signal=_risk_gated(_vwap_fade),
    ),
    'return-to-value': System(
        name='return-to-value',
        setup_tag='return-to-value',
        description='A discovery move exhausts and price breaks back inside the value area. Target VWAP.',
        warmup=150,
        signal=_risk_gated(_vwap_return),
    ),
    'valid-pullback': System(
        name='valid-pullback',
        setup_tag='valid-pullback',
        description='A pullback that actually took the prior candle\'s low (or high), entered at the block '
                    'it created. Colour of the candles is irrelevant.',
        warmup=120,
        signal=_risk_gated(_valid_pullback),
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
