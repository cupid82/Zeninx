"""
Strategies as code, so they can be replayed.

Not to be confused with `strategies.py`, which reads the markdown documents the
user writes. The two are the same idea at different stages:

    strategies.py   a document. Prose, given to the model as context, scored
                    against whatever the model tagged with its `setup_tags`.

    systems.py      an executable version of one. No prose, no judgement, no
                    model — a function that looks at bar i and returns a trade
                    or nothing, so `backtest.py` can run it ten thousand times.

`setup_tag` is what joins them, and it is always the first entry of the
document's `setup_tags:`. That is what lands a backtest under the right
document in the strategy index, so a method the paper account has traded four
times gets its verdict from thousands of replayed trades instead.

ONE SYSTEM PER DOCUMENT, AND NO OTHERS. `SYSTEMS` below is exactly the setup
documents in `brain-data/strategies/` — same names, same count, one to one. If
you write a new strategy document, Resources mode will report it as having no
code until it is coded here; if you delete one, the system goes with it. That
correspondence is checked by `tests.TestVaultSystems`, which fails when a
system's tag matches no document or more than one.

`BASELINES` is separate and is not part of that set. The three systems in it —
a trend pullback, a Donchian breakout, an RSI reversion — are engine fixtures:
generic, well understood, and useful for proving the replay machinery works on
synthetic candles. They are not strategies from the vault, they are not shown
anywhere in the app, and `compare` does not run them.

A signal returns levels, never a size. Position sizing is the engine's job and
comes from the stop, the same rule note 22 §4 puts on the live model: the stop
comes from the chart and the size follows from it, never the other way round.

TWO MODELLING COMPROMISES, stated once and true of everything below.

*The fill.* The engine fills a signal at the open of the next bar, as a market
order. Several of these methods specify a resting limit inside a level — IOFED's
one tick above the gap boundary is the clearest case, and its whole point is the
fill you get rather than the direction you picked. Replayed here they enter a
bar later and at the market, which is strictly the more pessimistic assumption
and is not the same trade. Read their backtests as "was the idea right", never
as "this is what the entry drill returns".

*The timeframe.* Several methods are written as multi-timeframe: find the array
on the 15m, execute on the 1m. The engine replays one candle array. Where that
matters the system says so in `needs`, and the page prints it next to a run
that produced no trades — which is the honest reason, rather than leaving the
row looking like a failure.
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
    #: What this system needs from the candles that not every series has — a
    #: market that closes, a one-minute clock, real volume. Empty when it runs
    #: anywhere. Printed beside a run that produced nothing, so "0 trades"
    #: reads as "wrong data" rather than "no edge" when that is the truth.
    needs: str = ''

    def to_dict(self) -> dict:
        return {
            'name': self.name,
            'setup_tag': self.setup_tag,
            'description': self.description,
            'warmup': self.warmup,
            'needs': self.needs,
        }


# ---------------------------------------------------------------------------
# The engine fixtures
#
# Three generic systems that are not from the vault and are not shown in the
# app. They exist because the replay machinery has to be testable on synthetic
# candles without dragging a real strategy into it, and because the rule engine
# learns by *comparison* — `propose_from_cohorts` needs contrast to conclude
# anything at all, and these are cheap, legible contrast.
#
# Registered in BASELINES at the bottom, never in SYSTEMS.
# ---------------------------------------------------------------------------


# 1. Trend pullback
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
# The rest of the vault
#
# One function per remaining document. Where a method names a level the shapes
# in `patterns.py` supply it; where a method names a *judgement* — "aggressive
# movement", "very weak volume", "significant delta" — the constant it becomes
# lives in `patterns.py` under its own name, so the guess is visible and shared
# rather than reinvented here eighteen times.
# ---------------------------------------------------------------------------


def _pool_above(ind: Indicators, i: int, close: float) -> float | None:
    """The nearest buy-side pool above price: relative equals first, then the swing."""
    level = patterns.relative_equal_highs(ind, i) or ind.swing_high(i, span=3)
    return level if level is not None and level > close else None


def _pool_below(ind: Indicators, i: int, close: float) -> float | None:
    level = patterns.relative_equal_lows(ind, i) or ind.swing_low(i, span=3)
    return level if level is not None and level < close else None


def _draw(direction: str, ind: Indicators, i: int, close: float, stop: float, multiple: float = 2.0):
    """
    The objective: the nearest pool in the direction, or a multiple of the risk.

    Almost every document in the vault says "target the next liquidity pool or
    inefficiency" and none of them says what to do when there is not one on the
    chart. The fallback is a stated R multiple rather than a level invented out
    of nothing.
    """
    pool = _pool_above(ind, i, close) if direction == 'long' else _pool_below(ind, i, close)
    if pool is not None:
        return pool
    risk = abs(close - stop)
    return close + multiple * risk if direction == 'long' else close - multiple * risk


def _levelled(direction: str, close: float, stop: float, target: float, reason: str) -> Signal | None:
    """
    A signal, or nothing if its levels are on the wrong side of the close.

    The single guard every strategy below routes through. A long whose stop sits
    above the entry is not a tight stop, it is a sign error, and the engine
    would open the position and close it on the same bar — so it is refused here
    rather than measured.
    """
    if direction == 'long':
        if not stop < close < target:
            return None
    elif not target < close < stop:
        return None
    return Signal(direction, stop, target, reason)


def _average_volume(ind: Indicators, i: int, window: int = 20) -> float:
    """Mean volume of the bars *before* `i`, so the current bar can be compared to it."""
    start = max(0, i - window)
    values = [patterns.volume_at(ind, j) for j in range(start, i)]
    return sum(values) / len(values) if values else 0.0


# -- ICT: the entry models --------------------------------------------------


def _consecutive_order_block(ind: Indicators, i: int) -> Signal | None:
    """
    The whole run of same-close candles, entered at the earliest one's opening price.

    Lectures 6, 7 and 20, and the level is the point: an order block is not the
    last down-close candle before a rally, it is every consecutive down-close
    candle in that run, anchored on the extreme *opening price*. Getting it
    wrong puts the entry several handles from where the algorithm references,
    which is why the source calls it out as material his own students had not
    seen.

    Two gates beyond the shape, both stated as disqualifiers:

    * **Validation.** A later candle has to have *closed* beyond the anchor. A
      wick through it is price visiting; a close beyond it is the change in the
      state of delivery actually happening.
    * **The narrative check.** Measured from the anchor down to the run's body
      low, the bodies since must have held the upper half. Wicks may do the
      damage; bodies may not.
    """
    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]

    for direction, way in (('bullish', 'up'), ('bearish', 'down')):
        # The block is read behind the impulse that left it, not behind the
        # current bar. "Extend that opening price forward in time and enter when
        # price returns to it" — the return can be twenty bars later, and asking
        # for the block behind bar `i` would only ever find one two bars old.
        impulse = next(
            (
                j
                for j in range(i - 2, max(0, i - 40), -1)
                if (moved := patterns.displacement(ind, j)) and moved.direction == way
            ),
            None,
        )
        if impulse is None:
            continue

        block = patterns.order_block(ind, impulse, direction)
        if block is None or block.end >= i - 1:
            continue

        # Validation, and *when* it happened. The source's order is: a candle
        # closes beyond the opening price, then the level is extended forward,
        # then you enter on the return. Everything before that close is the
        # impulse leaving the block, and judging the retest by it would fail
        # every time — the candle that leaves a bullish block opens at its floor.
        after = range(block.end + 1, i + 1)
        if direction == 'bullish':
            left = next((j for j in after if ind.closes[j] > block.anchor), None)
        else:
            left = next((j for j in after if ind.closes[j] < block.anchor), None)
        if left is None or left >= i:
            continue

        if direction == 'bullish':
            half = (block.anchor + block.low) / 2
            # The narrative check, applied where it belongs: of the bars that
            # have come back into the block since it was validated, the bodies
            # must have held its upper half. Wicks may do the damage.
            visits = [j for j in range(left + 1, i + 1) if ind.lows[j] <= block.high]
            if any(patterns.body_bottom(ind, j) < half for j in visits):
                continue
            # Price has come back to the opening price and is holding above it.
            if not (ind.lows[i] <= block.anchor < close):
                continue
            stop = min(ind.lows[block.start : block.end + 1]) - 0.1 * atr
            return _levelled(
                'long', close, stop, _draw('long', ind, i, close, stop),
                f'returned to the block opening at {block.anchor:.2f}',
            )

        half = (block.anchor + block.high) / 2
        visits = [j for j in range(left + 1, i + 1) if ind.highs[j] >= block.low]
        if any(patterns.body_top(ind, j) > half for j in visits):
            continue
        if not (ind.highs[i] >= block.anchor > close):
            continue
        stop = max(ind.highs[block.start : block.end + 1]) + 0.1 * atr
        return _levelled(
            'short', close, stop, _draw('short', ind, i, close, stop),
            f'returned to the block opening at {block.anchor:.2f}',
        )

    return None


def _inversion_fvg(ind: Indicators, i: int) -> Signal | None:
    """
    A gap that failed, flipped, and is now being retested from the other side.

    Lectures 2, 17 and 18. A bullish gap price closes below stops being support
    and becomes resistance; the retest of that flipped level is a continuation
    entry and the documented way back in after being stopped out.

    The single stated disqualifier is a body rule and it is enforced as one:
    the body must never close back past the midpoint. A wick may.

    The source drops to a 15- or 30-second chart to take the first gap that
    forms there and enters via IOFED. The engine has one candle array, so this
    enters on the inversion gap itself — a worse fill than the drill gets, and
    the same idea.
    """
    gap = patterns.inversion_gap(ind, i)
    atr = ind.atr(14)[i]
    if gap is None or not atr or i <= gap.index + 2:
        return None

    close = ind.closes[i]

    # An inverted BISI is resistance — the shape is unchanged, the role flipped.
    if gap.kind == 'bisi':
        if not (ind.highs[i] >= gap.low and close < gap.midpoint):
            return None
        stop = gap.high + 0.1 * atr
        return _levelled(
            'short', close, stop, _draw('short', ind, i, close, stop),
            f'inversion gap {gap.low:.2f}-{gap.high:.2f} held as resistance',
        )

    if not (ind.lows[i] <= gap.high and close > gap.midpoint):
        return None
    stop = gap.low - 0.1 * atr
    return _levelled(
        'long', close, stop, _draw('long', ind, i, close, stop),
        f'inversion gap {gap.low:.2f}-{gap.high:.2f} held as support',
    )


def _trend_line_phantom(ind: Indicators, i: int) -> Signal | None:
    """
    The diagonal a retail trader would have drawn, faded on the break.

    Lecture 20, and the framing matters more than the line: the line has no
    power, the orders resting along it do. "Connected dots is not what we do
    here."

    Stated as a **confluence, not a trigger**, so it is gated on the trend
    already pointing that way and on the break bar actually displacing. Spotting
    a tidy diagonal is not by itself a reason to do anything, and without those
    gates this is exactly the trendline trading the method argues against.
    """
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    atr = ind.atr(14)[i]
    if fast is None or slow is None or not atr or i < 2:
        return None

    close, previous = ind.closes[i], ind.closes[i - 1]
    moved = patterns.displacement(ind, i)
    if moved is None:
        return None

    if fast < slow and moved.direction == 'down':
        line = patterns.trendline(ind, i, 'lows')
        if line is None:
            return None
        here, before = line[0] * i + line[1], line[0] * (i - 1) + line[1]
        if not (previous > before and close < here):
            return None
        high = ind.swing_high(i, span=3)
        if high is None or high <= close:
            return None
        stop = high + 0.1 * atr
        return _levelled(
            'short', close, stop, _draw('short', ind, i, close, stop),
            'broke the diagonal the lows were resting on',
        )

    if fast > slow and moved.direction == 'up':
        line = patterns.trendline(ind, i, 'highs')
        if line is None:
            return None
        here, before = line[0] * i + line[1], line[0] * (i - 1) + line[1]
        if not (previous < before and close > here):
            return None
        low = ind.swing_low(i, span=3)
        if low is None or low >= close:
            return None
        stop = low - 0.1 * atr
        return _levelled(
            'long', close, stop, _draw('long', ind, i, close, stop),
            'broke the diagonal the highs were resting on',
        )

    return None


# -- ICT: the timed strategies ----------------------------------------------


def _opening_range_midgap(ind: Indicators, i: int) -> Signal | None:
    """
    The 70% trade: the market opens away from settlement and returns to the middle of it.

    The one setup in the series that needs **no bias** — you are not predicting
    direction, you are trading a level price tends to come back to. Measured at
    09:30 New York against the previous session's close, traded between 09:30
    and 10:00, and the objective is the midgap: correctly *consequent
    encroachment*, not mean threshold.

    The size floor is restated. The source says 30 handles and says in the same
    breath that the figure is NQ's and does not transfer; OPENING_GAP_MIN_ATR is
    that gate in ATR so it means the same thing on gold and on BTC.

    No stop is given for this trade anywhere in the series. The opening range's
    own extreme is used, which is the tightest structural level that exists
    before 10:00 — and it is ours, not the source's.
    """
    days = patterns.calendar(ind)
    atr = ind.atr(14)[i]
    if days is None or not atr:
        return None

    opening = patterns.session_bars(ind, i, patterns.NY_OPEN_MIN, patterns.NY_OPENING_RANGE_END)
    if not opening or opening[-1] != i:
        return None

    first = opening[0]
    today = days[first][0]

    # The previous session's last regular-hours bar — the settlement side of the gap.
    settlement = None
    for j in range(first - 1, max(-1, first - 500), -1):
        if days[j][0] == today:
            continue
        if days[j][1] < patterns.NY_CLOSE_MIN:
            settlement = j
            break
    if settlement is None:
        return None

    open_price, settled = ind.opens[first], ind.closes[settlement]
    if abs(open_price - settled) < patterns.OPENING_GAP_MIN_ATR * atr:
        return None

    midgap = (open_price + settled) / 2
    close = ind.closes[i]

    # "As soon as there is visible range between price and the midpoint."
    if abs(midgap - close) < 0.25 * atr:
        return None

    if close < midgap:
        stop = min(ind.lows[j] for j in opening) - 0.1 * atr
        return _levelled('long', close, stop, midgap, f'midgap at {midgap:.2f}')

    stop = max(ind.highs[j] for j in opening) + 0.1 * atr
    return _levelled('short', close, stop, midgap, f'midgap at {midgap:.2f}')


def _first_presentation_fvg(ind: Indicators, i: int) -> Signal | None:
    """
    The first gap of the 09:30-10:00 opening range, carried until 15:45.

    Lectures 16 and 19. Not a one-shot entry — a level the session keeps
    referring back to, and the demonstrated case put the low of the day at the
    bottom of that morning's gap at 15:45 exactly.

    One filter does most of the work and it is kept: the **imbalance candle must
    be 09:31 or later**. The 09:30 candle does not exist on a regular-hours
    chart, so a gap built on it is an artefact of the electronic-hours chart,
    and a real gap has to be valid on both.

    That filter is also why this needs one-minute candles. On a 15-minute series
    the opening range is two bars and no three-candle gap can complete inside it
    with an imbalance candle after 09:31 — the strategy stands aside rather than
    relaxing its own rule, and reports zero trades. That is the correct answer
    on the wrong data.
    """
    clock = patterns.ny_clock(ind, i)
    atr = ind.atr(14)[i]
    if clock is None or not atr:
        return None
    if not patterns.NY_OPEN_MIN <= clock[1] < patterns.NY_CARRY_END_MIN:
        return None

    gap = None
    for j in patterns.session_bars(ind, i, patterns.NY_OPEN_MIN, patterns.NY_OPENING_RANGE_END):
        found = patterns.fair_value_gap(ind, j)
        if found is None:
            continue
        stamp = patterns.ny_clock(ind, found.index)
        if stamp is None or stamp[1] < patterns.NY_OPEN_MIN + 1:
            continue
        gap = found
        break

    if gap is None or i <= gap.index + 2:
        return None

    close = ind.closes[i]

    if gap.kind == 'bisi':
        if not (ind.lows[i] <= gap.high and close > gap.low):
            return None
        stop = gap.low - 0.1 * atr
        return _levelled(
            'long', close, stop, _draw('long', ind, i, close, stop),
            f'first presentation gap {gap.low:.2f}-{gap.high:.2f}',
        )

    if not (ind.highs[i] >= gap.low and close < gap.high):
        return None
    stop = gap.high + 0.1 * atr
    return _levelled(
        'short', close, stop, _draw('short', ind, i, close, stop),
        f'first presentation gap {gap.low:.2f}-{gap.high:.2f}',
    )


def _power_three(ind: Indicators, i: int) -> Signal | None:
    """
    Which side gets taken first after 09:30 decides what kind of day it is.

    Lecture 11. Frame the session's buy side and sell side before the open,
    looking back only as far as 07:00. Sell side taken first is stage one of an
    up-close day and that run down is the Judas swing; the trade is anywhere
    inside the band from the day's low back up to the 09:30 open. "You do not
    need the low tick — you are hunting inside a range."

    The stop rule that is actually stated is one this engine cannot express:
    work out where the 11:30-13:30 lunch macro could retrace to and do not put
    your stop within its reach. Replayed, the stop sits below the Judas low and
    therefore gets taken on some days the real rule would have survived. Read
    the result as a floor.
    """
    atr = ind.atr(14)[i]
    if not atr:
        return None

    pre = patterns.session_bars(ind, i, patterns.NY_PREMARKET_START_MIN, patterns.NY_OPEN_MIN)
    rth = patterns.session_bars(ind, i, patterns.NY_OPEN_MIN, patterns.NY_CLOSE_MIN)
    if not pre or len(rth) < 2 or rth[-1] != i:
        return None

    buy_side = max(ind.highs[j] for j in pre)
    sell_side = min(ind.lows[j] for j in pre)

    first_taken = None
    for j in rth:
        below, above = ind.lows[j] < sell_side, ind.highs[j] > buy_side
        if below and above:
            # Both in one bar: the source calls that 50/50 and no trade.
            return None
        if below:
            first_taken = 'sell'
            break
        if above:
            first_taken = 'buy'
            break
    if first_taken is None:
        return None

    session_open = ind.opens[rth[0]]
    close = ind.closes[i]

    if first_taken == 'sell':
        low = min(ind.lows[j] for j in rth)
        if not low <= close <= session_open:
            return None
        stop = low - 0.1 * atr
        target = buy_side if buy_side > close else close + 2 * (close - stop)
        return _levelled('long', close, stop, target, 'sell side taken first — an up-close day')

    high = max(ind.highs[j] for j in rth)
    if not session_open <= close <= high:
        return None
    stop = high + 0.1 * atr
    target = sell_side if sell_side < close else close - 2 * (stop - close)
    return _levelled('short', close, stop, target, 'buy side taken first — a down-close day')


def _macro_window(ind: Indicators, i: int) -> Signal | None:
    """
    Only inside a macro, and only on the array the selection rule picks.

    Lectures 3, 7, 12 and 20. This is a **timing filter** rather than a setup —
    the source says so outright — so what is coded is the filter plus the one
    mechanical rule it comes with: inside HH:50 to HH+1:10 the algorithm goes to
    a short-term low, a short-term high, or an inefficiency, and *these cannot
    occupy the same space at the same time*. "Check for a gap first; if there is
    no gap, use the order block; if neither, use the short-term high or low."

    So the draw is the nearer pool, and the entry array is whichever of the
    three is present, in that order.

    Which macros are better than others is explicitly withheld by the source, so
    every window is treated alike. On series coarser than 15 minutes the filter
    would admit every bar and is refused instead — see `patterns.in_macro_window`.
    """
    if not patterns.in_macro_window(ind, i):
        return None

    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]
    above, below = _pool_above(ind, i, close), _pool_below(ind, i, close)
    if above is None and below is None:
        return None

    if above is None:
        direction = 'short'
    elif below is None:
        direction = 'long'
    else:
        direction = 'long' if (above - close) <= (close - below) else 'short'

    stop = None
    reason = ''

    if direction == 'long':
        for gap in patterns.open_gaps(ind, i, lookback=20, kind='bisi'):
            if gap.contains(ind.lows[i]):
                stop, reason = gap.low - 0.1 * atr, 'macro into a gap'
                break
        if stop is None:
            block = patterns.order_block(ind, i, 'bullish')
            if block is not None and ind.lows[i] <= block.high:
                stop, reason = block.low - 0.1 * atr, 'macro into an order block'
        if stop is None:
            # The third item on the source's list is a short-term high or low,
            # and that is where the algorithm is *going*, not a place to enter
            # from — it is already the draw above. With no gap and no block
            # there is no array to put a stop behind, so there is no trade.
            return None
        return _levelled('long', close, stop, above, reason)

    for gap in patterns.open_gaps(ind, i, lookback=20, kind='sibi'):
        if gap.contains(ind.highs[i]):
            stop, reason = gap.high + 0.1 * atr, 'macro into a gap'
            break
    if stop is None:
        block = patterns.order_block(ind, i, 'bearish')
        if block is not None and ind.highs[i] >= block.low:
            stop, reason = block.high + 0.1 * atr, 'macro into an order block'
    if stop is None:
        return None
    return _levelled('short', close, stop, below, reason)


def _event_horizon(ind: Indicators, i: int) -> Signal | None:
    """
    The gray pool between two opening gaps, traded as the draw it is.

    Lecture 16 is explicit that the Event Horizon is a **draw, not an entry** —
    "take a position with any of the entry models and target the Event Horizon
    zone". So the zone supplies the objective and displacement toward it
    supplies the entry, and the stop comes from the swing behind the move.

    Requires a market that actually closes. An opening gap is the distance price
    travelled while the exchange was shut, and on 24/7 crypto that distance is
    usually zero — this reports no trades there, correctly, rather than
    inventing gaps out of consecutive bars.
    """
    zone = patterns.event_horizon(ind, i)
    atr = ind.atr(14)[i]
    if zone is None or not atr:
        return None

    low, mid, high = zone
    moved = patterns.displacement(ind, i)
    if moved is None:
        return None

    close = ind.closes[i]

    if close > high and moved.direction == 'down':
        swing = ind.swing_high(i, span=3)
        if swing is None or swing <= close:
            return None
        return _levelled('short', close, swing + 0.1 * atr, mid, f'drawn to the gray pool at {mid:.2f}')

    if close < low and moved.direction == 'up':
        swing = ind.swing_low(i, span=3)
        if swing is None or swing >= close:
            return None
        return _levelled('long', close, swing - 0.1 * atr, mid, f'drawn to the gray pool at {mid:.2f}')

    return None


# -- PD Array A-Z -----------------------------------------------------------


def _breaker_unicorn(ind: Indicators, i: int) -> Signal | None:
    """
    Both pools taken, and the trapped traders' break-even exit defended.

    Episode 3. A breaker forms when price takes out a liquidity high *and* a
    liquidity low; the run of opposite-close candles inside the first leg is
    where the traders caught by it get out flat, and that exit is what holds
    price there.

    The overlap with a fair value gap is required rather than preferred — that
    overlap is the unicorn, the confluence the source calls the most important
    in the episode and the thing this setup is named after. A lone breaker is
    the weak version and there is no reason to measure the weak version.

    The mean threshold is the early warning, not the invalidation: price should
    not be closing past the midpoint of the bodies, so it is a gate on entry
    while the stop stays out beyond the far side.
    """
    zone = patterns.breaker(ind, i)
    atr = ind.atr(14)[i]
    if zone is None or not atr or zone.end >= i - 1:
        return None
    if not patterns.overlaps_inefficiency(ind, zone, i):
        return None

    close = ind.closes[i]

    if zone.direction == 'bearish':
        if not (ind.highs[i] >= zone.low and close < zone.mean_threshold):
            return None
        stop = zone.extreme + 0.1 * atr
        return _levelled(
            'short', close, stop, _draw('short', ind, i, close, stop),
            f'unicorn: breaker {zone.low:.2f}-{zone.high:.2f} on a gap',
        )

    if not (ind.lows[i] <= zone.high and close > zone.mean_threshold):
        return None
    stop = zone.extreme - 0.1 * atr
    return _levelled(
        'long', close, stop, _draw('long', ind, i, close, stop),
        f'unicorn: breaker {zone.low:.2f}-{zone.high:.2f} on a gap',
    )


def _mitigation_sfp(ind: Indicators, i: int) -> Signal | None:
    """
    A swing point price came back for and failed to take, then mitigated on the return.

    Episode 2, and one line separates it from the breaker: a breaker takes the
    liquidity out, a mitigation block fails to. The level is where institutions
    caught on the wrong side get out at break-even when price comes back.

    Two things the source insists on are enforced. The block is only active once
    price has **closed** through it rather than wicked; and the confluence is
    "the whole point" — a lone mitigation block with nothing stacked on it is
    the weak version, so an overlapping gap or volume imbalance is required.
    """
    zone = patterns.mitigation_block(ind, i)
    atr = ind.atr(14)[i]
    if zone is None or not atr or zone.end >= i - 1:
        return None
    if not patterns.overlaps_inefficiency(ind, zone, i):
        return None

    close = ind.closes[i]
    after = range(zone.end + 1, i)

    if zone.direction == 'bearish':
        if not any(ind.closes[j] < zone.low for j in after):
            return None
        if not (ind.highs[i] >= zone.low and close < zone.high):
            return None
        stop = zone.extreme + 0.1 * atr
        return _levelled(
            'short', close, stop, _draw('short', ind, i, close, stop),
            f'mitigation block {zone.low:.2f}-{zone.high:.2f}',
        )

    if not any(ind.closes[j] > zone.high for j in after):
        return None
    if not (ind.lows[i] <= zone.high and close > zone.low):
        return None
    stop = zone.extreme - 0.1 * atr
    return _levelled(
        'long', close, stop, _draw('long', ind, i, close, stop),
        f'mitigation block {zone.low:.2f}-{zone.high:.2f}',
    )


def _rejection_block(ind: Indicators, i: int) -> Signal | None:
    """
    Price sweeps the bodies at the extreme, gets into the wick, and turns.

    Episode 4. The bodies are where the volume is; the wick is manipulation.
    The trigger is precise and is the whole setup: price trades **above the
    candle bodies but not above the wick**, which means the liquidity at the
    bodies has been swept and price is now inside the manipulation zone.

    The outsider rule is a gate — these live at the very top or bottom of a
    move, never in the middle of a range — and it is enforced by requiring the
    block to own the window's extreme. The source also says they are respected
    most on a counter-trend move, which is the EMA gate below.
    """
    atr = ind.atr(14)[i]
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    if not atr or fast is None or slow is None:
        return None

    close = ind.closes[i]

    # "Respected most when price is making a counter-trend move" — so the
    # direction is decided by the trend, and only one block is ever looked for.
    if fast < slow:
        zone = patterns.rejection_block(ind, i, 'bearish')
        if zone is None or zone.end >= i - 1:
            return None
        # Above the bodies, not above the wick, and closing back under.
        if not (zone.low < ind.highs[i] <= zone.high and close < zone.low):
            return None
        stop = zone.extreme + 0.1 * atr
        return _levelled(
            'short', close, stop, _draw('short', ind, i, close, stop),
            f'swept the bodies at {zone.low:.2f}, inside the wick',
        )

    zone = patterns.rejection_block(ind, i, 'bullish')
    if zone is None or zone.end >= i - 1:
        return None
    if not (zone.low <= ind.lows[i] < zone.high and close > zone.high):
        return None
    stop = zone.extreme - 0.1 * atr
    return _levelled(
        'long', close, stop, _draw('long', ind, i, close, stop),
        f'swept the bodies at {zone.high:.2f}, inside the wick',
    )


def _reclaimed_order_block(ind: Indicators, i: int) -> Signal | None:
    """
    A block from the left side of the curve, defended once the curve has turned.

    Episode 5's market maker model. Order blocks formed on the first curve get
    reclaimed when price crosses back through them on the other side — a bearish
    block formed while price was still rising becomes resistance once price has
    traded below it and comes back.

    Steps 3 and 4 are the gates and the source says so: without displacement and
    a market structure shift you are not entering on a reclaimed block, you are
    entering on one price merely traded through. Both are required here.

    What is not coded is how to know which curve you are on in real time. The
    source treats that as given and calls it the hardest part of the method; the
    structure shift is the closest mechanical stand-in, and it is weaker.
    """
    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]
    recent = range(max(0, i - 20), i + 1)

    turned_down = any(patterns.structure_shift(ind, j) == 'bearish-mss' for j in recent)
    if turned_down and any(
        (moved := patterns.displacement(ind, j)) and moved.direction == 'down' for j in recent
    ):
        zone = patterns.reclaimed_block(ind, i, 'bearish')
        if zone is not None and ind.highs[i] >= zone.low and close < zone.high:
            stop = zone.extreme + 0.1 * atr
            return _levelled(
                'short', close, stop, _draw('short', ind, i, close, stop),
                f'reclaimed block {zone.low:.2f}-{zone.high:.2f}',
            )

    turned_up = any(patterns.structure_shift(ind, j) == 'bullish-mss' for j in recent)
    if turned_up and any(
        (moved := patterns.displacement(ind, j)) and moved.direction == 'up' for j in recent
    ):
        zone = patterns.reclaimed_block(ind, i, 'bullish')
        if zone is not None and ind.lows[i] <= zone.high and close > zone.low:
            stop = zone.extreme - 0.1 * atr
            return _levelled(
                'long', close, stop, _draw('long', ind, i, close, stop),
                f'reclaimed block {zone.low:.2f}-{zone.high:.2f}',
            )

    return None


# -- SMC video notes --------------------------------------------------------


def _liquidity_sweep_zone(ind: Indicators, i: int) -> Signal | None:
    """
    Wait for the pool to be cleared, *then* enter at the zone.

    The failure mode this exists to avoid is stated as the invalidation: price
    reaching the zone **without** sweeping the pool first, which inverts the
    read — the zone then gets used as a source of liquidity rather than as
    support, and price trades through it.

    So the order is enforced: relative equals form, price clears them, price
    arrives at the demand zone, and only a rejection with displacement away from
    the swept level is an entry. "Never enter just because a level was hit."
    """
    atr = ind.atr(14)[i]
    moved = patterns.displacement(ind, i)
    if not atr or moved is None:
        return None

    close = ind.closes[i]
    window = range(max(0, i - 6), i)

    pool = patterns.relative_equal_lows(ind, i)
    if pool is not None and moved.direction == 'up' and any(ind.lows[j] < pool for j in window):
        block = patterns.order_block(ind, i, 'bullish')
        if block is not None and ind.lows[i] <= block.high:
            stop = min(pool, block.low) - 0.1 * atr
            return _levelled(
                'long', close, stop, _draw('long', ind, i, close, stop),
                f'equal lows at {pool:.2f} swept, zone held',
            )

    pool = patterns.relative_equal_highs(ind, i)
    if pool is not None and moved.direction == 'down' and any(ind.highs[j] > pool for j in window):
        block = patterns.order_block(ind, i, 'bearish')
        if block is not None and ind.highs[i] >= block.low:
            stop = max(pool, block.high) + 0.1 * atr
            return _levelled(
                'short', close, stop, _draw('short', ind, i, close, stop),
                f'equal highs at {pool:.2f} swept, zone held',
            )

    return None


def _smc_continuation(ind: Indicators, i: int) -> Signal | None:
    """
    Four gates, in order, and criterion four is the one that matters.

    The Smart Risk continuation model. A change of character after price reacts
    to the zone, a break of structure confirming the new direction, an
    inefficiency left behind proving the move had force, and static liquidity
    near the point of interest that price sweeps **before** entering the zone.

    The source's own note is that criterion 4 is the one people skip and the one
    the model leans on, so it is not optional here.

    Written as two timeframes — zones and the objective on the 15m, the change
    of character and the entry on the 1m. The engine has one candle array, so
    all four gates are read on the series being replayed. That makes it a
    single-timeframe approximation of a multi-timeframe method, and the entry
    will be coarser than the model's.
    """
    atr = ind.atr(14)[i]
    if not atr:
        return None

    close = ind.closes[i]
    swept = patterns.sweep(ind, i)
    if swept is None:
        return None

    for direction, mss, bos, kind in (
        ('long', 'bullish-mss', 'bullish-bos', 'bisi'),
        ('short', 'bearish-mss', 'bearish-bos', 'sibi'),
    ):
        # 1. The change of character.
        choch = next(
            (j for j in range(i - 1, max(0, i - 30), -1) if patterns.structure_shift(ind, j) == mss),
            None,
        )
        if choch is None:
            continue

        # 2. A break of structure after it, confirming a new trend.
        if not any(patterns.structure_shift(ind, j) == bos for j in range(choch + 1, i + 1)):
            continue

        # 3. An inefficiency left behind by *that* move — so the gap has to
        # have formed after the change of character, not merely be nearby.
        #
        # A fixed lookback rather than one measured from `choch`: a window whose
        # width changes every bar shares no cached answer with the bar before
        # it, and this gate is asked on every bar of a 70,000-bar replay.
        if not any(gap.index > choch for gap in patterns.open_gaps(ind, i, lookback=40, kind=kind)):
            continue

        # 4. The pool near the zone, taken before the zone is entered.
        block = patterns.order_block(ind, i, 'bullish' if direction == 'long' else 'bearish')
        if block is None:
            continue

        if direction == 'long':
            if swept.side != 'sell' or not ind.lows[i] <= block.high:
                continue
            stop = block.low - 0.1 * atr
            target = ind.swing_high(i, span=3)
            if target is None or target <= close:
                target = close + 2 * (close - stop)
            return _levelled('long', close, stop, target, 'four criteria met, buy limit at the zone')

        if swept.side != 'buy' or not ind.highs[i] >= block.low:
            continue
        stop = block.high + 0.1 * atr
        target = ind.swing_low(i, span=3)
        if target is None or target >= close:
            target = close - 2 * (stop - close)
        return _levelled('short', close, stop, target, 'four criteria met, sell limit at the zone')

    return None


# -- Order Flow Bootcamp ----------------------------------------------------
#
# The two setups the module docstring in patterns.py is most careful about.
# Their confirmation is the aggressive/passive split of individual prints and
# candles do not carry it; `patterns.bar_delta` estimates it from where each
# bar closed in its own range and is a proxy, named as one. Everything below
# inherits that caveat and none of it is the footprint.


def _absorption_reversal(ind: Indicators, i: int) -> Signal | None:
    """
    Aggression that could not move price, then the other side arriving.

    Day 4's inference chain, and the **two-step rule** is the whole caveat:
    absorption verifies the passive side is present, opposing aggression
    verifies the aggressive side is present, and you need both. "There's going
    to be days where you see a lot of delta build up and then price is just
    going to break through that delta." So the absorption is read on the
    previous bar and the entry needs this bar to actually turn, on volume.

    CLC is enforced too — Context, Location, Confirmation, all three. Absorption
    read at a location you did not pre-mark is a low-quality trade even when the
    read is correct, so a swing extreme or a zone is required underneath it.

    Target is the point of control first, which is the source's own correction
    to the earlier lesson's "opposite edge of value".
    """
    read = patterns.absorption(ind, i - 1) if i >= 1 else None
    atr = ind.atr(14)[i]
    if read is None or not atr:
        return None

    close, open_ = ind.closes[i], ind.opens[i]
    average = _average_volume(ind, i)
    if average <= 0 or patterns.volume_at(ind, i) <= average:
        return None

    value = patterns.value_area(ind, i)
    window = range(max(0, i - 8), i + 1)

    if read == 'bullish':
        pivot = ind.swing_low(i, span=3)
        block = patterns.order_block(ind, i, 'bullish')
        located = (pivot is not None and ind.lows[i - 1] <= pivot + 0.5 * atr) or (
            block is not None and ind.lows[i - 1] <= block.high
        )
        if not located or close <= open_ or patterns.bar_delta(ind, i) <= 0:
            return None

        stop = min(ind.lows[j] for j in window) - 0.1 * atr
        target = value[1] if value and value[1] > close else None
        if target is None:
            target = _draw('long', ind, i, close, stop)
        return _levelled('long', close, stop, target, 'selling absorbed, buyers stepped in')

    pivot = ind.swing_high(i, span=3)
    block = patterns.order_block(ind, i, 'bearish')
    located = (pivot is not None and ind.highs[i - 1] >= pivot - 0.5 * atr) or (
        block is not None and ind.highs[i - 1] >= block.low
    )
    if not located or close >= open_ or patterns.bar_delta(ind, i) >= 0:
        return None

    stop = max(ind.highs[j] for j in window) + 0.1 * atr
    target = value[1] if value and value[1] < close else None
    if target is None:
        target = _draw('short', ind, i, close, stop)
    return _levelled('short', close, stop, target, 'buying absorbed, sellers stepped in')


def _balance_range_extremes(ind: Indicators, i: int) -> Signal | None:
    """
    At the low of a balance range you may look long, and only long.

    Days 2, 3, 6 and 16, and the directional filter is stated as a hard rule
    rather than a preference: at the low of the range expect responsive buying
    and look long; do not get short there unless sellers break it *and* show
    acceptance below. That asymmetry is the setup.

    The range is the volume value area, which is where the source's own levels
    come from when no supply or demand zone is near price. The first objective
    is the point of control, then the opposite edge.

    Width is a gate. The source puts 18-26 points as untradeable and 50-70 as
    easy on ES; restated in ATR because a point figure does not transfer, and
    without it this fires inside noise all day.
    """
    value = patterns.value_area(ind, i)
    atr = ind.atr(14)[i]
    if value is None or not atr:
        return None

    low_edge, poc, high_edge = value
    if high_edge - low_edge < 2 * atr:
        return None

    close, open_ = ind.closes[i], ind.opens[i]
    average = _average_volume(ind, i)

    # At the low: probed the edge, closed back inside, and someone responded.
    if ind.lows[i] <= low_edge < close:
        responded = patterns.absorption(ind, i) == 'bullish' or (
            close > open_ and average > 0 and patterns.volume_at(ind, i) > average
        )
        if not responded:
            return None
        stop = ind.lows[i] - 0.1 * atr
        target = poc if poc > close else _draw('long', ind, i, close, stop)
        return _levelled('long', close, stop, target, 'responsive buying at the range low')

    if ind.highs[i] >= high_edge > close:
        responded = patterns.absorption(ind, i) == 'bearish' or (
            close < open_ and average > 0 and patterns.volume_at(ind, i) > average
        )
        if not responded:
            return None
        stop = ind.highs[i] + 0.1 * atr
        target = poc if poc < close else _draw('short', ind, i, close, stop)
        return _levelled('short', close, stop, target, 'responsive selling at the range high')

    return None


def _node(ind: Indicators, i: int, touched: str) -> tuple[float, float] | None:
    """
    The low volume node this bar is trading into, or None.

    `touched` is 'from_below' when price came up into a node that is not below
    it, 'from_above' for the mirror. Standing *inside* the node counts — the
    source's tight stop is the swing extreme "inside the LVN", so being in there
    is the normal case rather than an edge one. Nearest first, because a node
    ten ATR away is not the one price is reacting to.
    """
    close = ind.closes[i]
    nodes = patterns.low_volume_nodes(ind, i)

    if touched == 'from_below':
        candidates = [n for n in nodes if close <= n[1] and ind.highs[i] >= n[0]]
        return min(candidates, key=lambda n: n[0]) if candidates else None

    candidates = [n for n in nodes if close >= n[0] and ind.lows[i] <= n[1]]
    return max(candidates, key=lambda n: n[1]) if candidates else None


def _lvn_continuation(ind: Indicators, i: int) -> Signal | None:
    """
    Prices the market called unfair, defended by whoever made them unfair.

    Days 11 and 12. Value builds, price breaks out of it aggressively, and the
    range it travelled through transacted almost nothing — an LVN *is* a fair
    value gap, "the distance in between where most of the volume was
    transacted". When price comes back, the same participants should reload.

    Three of the four steps are here. **Origin**: an order block on the right
    side of the node, which is the bounce that created it. **Retrace**: price
    back inside. **Confirmation**: weak volume on the way back and real volume
    on the turn — combination B from the source's table, which is the one
    candles can express. **Significance** cannot be checked as the source means
    it, so it is approximated by the node having been made on above-average
    volume.

    The context gate is enforced, and it is the make-or-break one: looking long
    into an LVN next to *supply* is on the avoid list, so the block underneath
    has to be demand.

    The stop is the tight version — the swing extreme inside the node, which
    invalidates this entry rather than the whole thesis. The source prefers it
    and says so.
    """
    atr = ind.atr(14)[i]
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    if not atr or fast is None or slow is None or not ind.has_volume():
        return None

    close, open_ = ind.closes[i], ind.opens[i]
    average = _average_volume(ind, i)
    if average <= 0:
        return None

    # Weak on the way back in — "very weak selling on the retracement".
    quiet = all(patterns.volume_at(ind, j) < average for j in range(max(0, i - 2), i))

    if fast > slow:
        node = _node(ind, i, 'from_above')
        if node is None or not quiet:
            return None
        if close <= open_ or patterns.volume_at(ind, i) <= average:
            return None
        block = patterns.order_block(ind, i, 'bullish')
        # "LVN inside or next to a demand zone, looking long: good trade."
        # A zone sitting entirely above the node is supply overhead, which is
        # the row of the table that says avoid.
        if block is None or block.low > node[1]:
            return None
        stop = ind.lows[i] - 0.1 * atr
        return _levelled(
            'long', close, stop, _draw('long', ind, i, close, stop),
            f'defended the low volume node {node[0]:.2f}-{node[1]:.2f}',
        )

    node = _node(ind, i, 'from_below')
    if node is None or not quiet:
        return None
    if close >= open_ or patterns.volume_at(ind, i) <= average:
        return None
    block = patterns.order_block(ind, i, 'bearish')
    if block is None or block.high < node[0]:
        return None
    stop = ind.highs[i] + 0.1 * atr
    return _levelled(
        'short', close, stop, _draw('short', ind, i, close, stop),
        f'defended the low volume node {node[0]:.2f}-{node[1]:.2f}',
    )


def _lvn_inversion(ind: Indicators, i: int) -> Signal | None:
    """
    The node broke instead of holding, which is not a missed trade — it is the trade.

    The other half of the continuation setup. "They're either going to be
    rejection zones, or price is going to move through them very quickly because
    there's no volume traded there." When it breaks, the narrative flips:
    bullish above the node, bearish below it.

    The sequence is the whole thing — broken through, then the *new* controlling
    side reloading inside it on the retest, then aggression. Entering on the
    break itself without the retest is a different trade and a worse one.
    """
    atr = ind.atr(14)[i]
    if not atr or not ind.has_volume():
        return None

    close, open_ = ind.closes[i], ind.opens[i]
    average = _average_volume(ind, i)
    if average <= 0:
        return None

    broke = range(max(0, i - 6), i)

    # Broken downward: the node now sits above, and the retest is a short.
    node = _node(ind, i, 'from_below')
    if node is not None and any(ind.closes[j] < node[0] for j in broke):
        if close < open_ and close < node[0] and patterns.volume_at(ind, i) > average:
            stop = max(ind.highs[j] for j in range(max(0, i - 2), i + 1)) + 0.1 * atr
            return _levelled(
                'short', close, stop, _draw('short', ind, i, close, stop),
                f'node {node[0]:.2f}-{node[1]:.2f} broke and was rejected on the retest',
            )

    node = _node(ind, i, 'from_above')
    if node is not None and any(ind.closes[j] > node[1] for j in broke):
        if close > open_ and close > node[1] and patterns.volume_at(ind, i) > average:
            stop = min(ind.lows[j] for j in range(max(0, i - 2), i + 1)) - 0.1 * atr
            return _levelled(
                'long', close, stop, _draw('long', ind, i, close, stop),
                f'node {node[0]:.2f}-{node[1]:.2f} broke and held on the retest',
            )

    return None


# ---------------------------------------------------------------------------
# The register
#
# One entry per document in `brain-data/strategies/`, in the same order the
# Strategy mode list shows them, with the same name. `setup_tag` is the first
# entry of that document's `setup_tags:` and is what joins a replayed trade back
# to the prose it came from.
# ---------------------------------------------------------------------------


SYSTEMS: dict[str, System] = {
    'absorption-reversal': System(
        name='absorption-reversal',
        setup_tag='absorption',
        description='One-sided delta across a batch of prices that failed to move price, then the '
                    'opposing side arriving on volume. Target the point of control.',
        warmup=150,
        signal=_risk_gated(_absorption_reversal),
        needs='Real volume, and a delta read that candles can only estimate.',
    ),
    'balance-range-extremes': System(
        name='balance-range-extremes',
        setup_tag='balance-range',
        description='At the low of a balance range look long and only long; at the high, short. '
                    'Value area edges from the volume profile, point of control as the first target.',
        warmup=150,
        signal=_risk_gated(_balance_range_extremes),
        needs='Real volume on the feed.',
    ),
    'breaker-unicorn': System(
        name='breaker-unicorn',
        setup_tag='breaker',
        description='Both a liquidity high and a liquidity low taken, entered at the trapped run of '
                    'candles — and only where a fair value gap overlaps it. That overlap is the unicorn.',
        warmup=120,
        signal=_risk_gated(_breaker_unicorn),
    ),
    'consecutive-candle-order-block': System(
        name='consecutive-candle-order-block',
        setup_tag='consecutive-ob',
        description='Every consecutive same-close candle in the run, entered at the earliest one\'s '
                    'opening price. Validated by a close beyond it; bodies must hold the upper half.',
        warmup=90,
        signal=_risk_gated(_consecutive_order_block),
    ),
    'event-horizon-draw': System(
        name='event-horizon-draw',
        setup_tag='event-horizon',
        description='The quadrants between two opening gaps act as a draw. Entered on displacement '
                    'toward the zone, targeting its midpoint.',
        warmup=200,
        signal=_risk_gated(_event_horizon),
        needs='A market that closes — opening gaps barely exist on 24/7 crypto.',
    ),
    'first-presentation-fvg': System(
        name='first-presentation-fvg',
        setup_tag='first-presentation',
        description='The first gap of the 09:30-10:00 opening range whose imbalance candle is 09:31 '
                    'or later, carried as a level until 15:45.',
        warmup=90,
        signal=_risk_gated(_first_presentation_fvg),
        needs='1-minute candles from a market that opens at 09:30 New York.',
    ),
    'fvg-change-of-character': System(
        name='fvg-change-of-character',
        setup_tag='fvg-choch',
        description='Price returns to an unfilled gap and CLOSES back through it. Stop past the gap, '
                    'target the nearest pool of relative equals.',
        warmup=90,
        signal=_risk_gated(_fvg_choch),
    ),
    'immediate-rebalance': System(
        name='immediate-rebalance',
        setup_tag='immediate-rebalance',
        description='An oversized candle whose very next candle trades back to its origin. A continuation '
                    'read, not a reversal. Stop past the big candle, target 2R.',
        warmup=60,
        signal=_risk_gated(_immediate_rebalance),
    ),
    'inversion-fvg-continuation': System(
        name='inversion-fvg-continuation',
        setup_tag='inversion-fvg',
        description='A gap price closed through reverses its role. Entered on the retest, and dead the '
                    'moment a body closes back past the midpoint.',
        warmup=90,
        signal=_risk_gated(_inversion_fvg),
        needs='The drill drops to 15-second candles to enter; replayed on one timeframe.',
    ),
    'iofed-breakaway-gap': System(
        name='iofed-breakaway-gap',
        setup_tag='iofed',
        description='A gap left by displacement out of a swept range — the breakaway gap — traded on the '
                    'retest. Stop past the far boundary, target 2R.',
        warmup=120,
        signal=_risk_gated(_iofed_gap),
    ),
    'liquidity-sweep-zone-entry': System(
        name='liquidity-sweep-zone-entry',
        setup_tag='liquidity-sweep',
        description='Equal lows cleared FIRST, then the demand zone, then a rejection that displaces. '
                    'Reaching the zone without the sweep is the stated failure.',
        warmup=120,
        signal=_risk_gated(_liquidity_sweep_zone),
    ),
    'lvn-continuation': System(
        name='lvn-continuation',
        setup_tag='fair-value-gap-lvn',
        description='Price back inside a low volume node next to the zone that created it, on weak '
                    'retrace volume and a real turn. Tight stop inside the node.',
        warmup=150,
        signal=_risk_gated(_lvn_continuation),
        needs='Real volume on the feed.',
    ),
    'lvn-inversion': System(
        name='lvn-inversion',
        setup_tag='lvn-inversion',
        description='The node broke instead of holding. Entered on the retest from the other side, '
                    'with the break.',
        warmup=150,
        signal=_risk_gated(_lvn_inversion),
        needs='Real volume on the feed.',
    ),
    'mitigation-block-sfp': System(
        name='mitigation-block-sfp',
        setup_tag='mitigation-block',
        description='A swing point price came back for and FAILED to take. Activated by a close through '
                    'the block, and only taken where another array overlaps it.',
        warmup=120,
        signal=_risk_gated(_mitigation_sfp),
    ),
    'opening-range-midgap': System(
        name='opening-range-midgap',
        setup_tag='midgap',
        description='The 09:30 open away from settlement, traded back to the middle of the gap between '
                    '09:30 and 10:00. Needs no bias at all.',
        warmup=90,
        signal=_risk_gated(_opening_range_midgap),
        needs='Intraday candles from a market that opens at 09:30 New York.',
    ),
    'order-block-continuation': System(
        name='order-block-continuation',
        setup_tag='ob-continuation',
        description='A break of structure WITH the trend, displaced, entered at the order block it left. '
                    'Stop below the block body, target the prior swing.',
        warmup=120,
        signal=_risk_gated(_order_block_continuation),
    ),
    'power-three-judas': System(
        name='power-three-judas',
        setup_tag='power-three',
        description='Whichever side of the pre-market range is taken first decides the day. Entered '
                    'anywhere in the band from the Judas extreme back to the 09:30 open.',
        warmup=90,
        signal=_risk_gated(_power_three),
        needs='Intraday candles with a New York pre-market and a regular session.',
    ),
    'pullback-mastery': System(
        name='pullback-mastery',
        setup_tag='valid-pullback',
        description='A pullback that actually took the prior candle\'s low (or high), entered at the block '
                    'it created. Colour of the candles is irrelevant.',
        warmup=120,
        signal=_risk_gated(_valid_pullback),
    ),
    'reclaimed-order-block': System(
        name='reclaimed-order-block',
        setup_tag='reclaimed-ob',
        description='A block from the left side of the curve, defended once displacement and a structure '
                    'shift say the curve has turned.',
        warmup=150,
        signal=_risk_gated(_reclaimed_order_block),
    ),
    'rejection-block': System(
        name='rejection-block',
        setup_tag='rejection-block',
        description='Price sweeps the bodies at the extreme of a move, gets inside the long wick but not '
                    'past it, and turns. Only at the outside of price action.',
        warmup=90,
        signal=_risk_gated(_rejection_block),
    ),
    'silver-bullet-macro': System(
        name='silver-bullet-macro',
        setup_tag='macro',
        description='Only inside HH:50-HH+1:10 New York, and only on the array the selection rule picks: '
                    'gap first, then the order block, then the short-term extreme.',
        warmup=90,
        signal=_risk_gated(_macro_window),
        needs='15-minute candles or finer; coarser and every bar would sit in a macro.',
    ),
    'smc-continuation-entry': System(
        name='smc-continuation-entry',
        setup_tag='smc-continuation',
        description='Change of character, break of structure, an inefficiency left behind, and the pool '
                    'near the zone swept before entry. All four, in that order.',
        warmup=120,
        signal=_risk_gated(_smc_continuation),
        needs='Written as 15m zones with 1m execution; replayed on one timeframe.',
    ),
    'sweep-displacement-reversal': System(
        name='sweep-displacement-reversal',
        setup_tag='sweep-reversal',
        description='A pool swept and rejected, a displaced move back into the range, and a market '
                    'structure shift behind it. Stop past the sweep, target 2R.',
        warmup=120,
        signal=_risk_gated(_sweep_reversal),
    ),
    'trend-line-phantom-fade': System(
        name='trend-line-phantom-fade',
        setup_tag='trend-line-phantom',
        description='The diagonal a retail trader would have drawn, faded on the break — and only when '
                    'the trend already pointed that way. A confluence, never a trigger.',
        warmup=120,
        signal=_risk_gated(_trend_line_phantom),
    ),
    'turtle-soup-reversal': System(
        name='turtle-soup-reversal',
        setup_tag='turtle-soup',
        description='Selling above an old high or buying below an old low, with the BODIES through the '
                    'level rather than the wicks. Quadrant-projection target.',
        warmup=120,
        signal=_risk_gated(_turtle_soup),
    ),
    'vwap-discovery-continuation': System(
        name='vwap-discovery-continuation',
        setup_tag='vwap-discovery',
        description='Acceptance outside the value area, then a pullback the band body-holds. Condition '
                    'established before the setup is looked at.',
        warmup=150,
        signal=_risk_gated(_vwap_discovery),
    ),
    'vwap-fade-extreme': System(
        name='vwap-fade-extreme',
        setup_tag='vwap-fade',
        description='A balanced day, a band wicked and refused with the body back inside. Target VWAP.',
        warmup=150,
        signal=_risk_gated(_vwap_fade),
    ),
    'vwap-return-to-value': System(
        name='vwap-return-to-value',
        setup_tag='return-to-value',
        description='A discovery move exhausts and price breaks back inside the value area. Target VWAP.',
        warmup=150,
        signal=_risk_gated(_vwap_return),
    ),
}


#: The engine fixtures. Not from the vault, not shown in the app, and not
#: included in a comparison — see the module docstring. `get` finds them so the
#: test suite and the CLI can still replay something generic on synthetic
#: candles without one of the user's strategies being involved.
BASELINES: dict[str, System] = {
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
}


def get(name: str) -> System:
    try:
        return SYSTEMS[name]
    except KeyError:
        pass

    try:
        return BASELINES[name]
    except KeyError:
        known = ', '.join(sorted(SYSTEMS))
        raise KeyError(f'no system called "{name}" — known systems: {known}') from None


def listing() -> list[dict]:
    """The strategies, and only the strategies. Fixtures are not part of the app."""
    return [system.to_dict() for system in SYSTEMS.values()]
