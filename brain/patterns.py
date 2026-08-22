"""
The vault's price-action objects, as functions that return numbers.

Every strategy in `brain-data/strategies/` is assembled from about ten shapes:
a fair value gap, an order block, a sweep, displacement, a shift in market
structure, a volume imbalance, an immediate rebalance, relative equal highs and
lows, a low volume node, and the VWAP value area. None of them existed as code.
This module is that layer, and `systems.py` and `dials.py` are written on top of
it rather than each re-deriving "what is an order block" in its own way.

CAUSALITY, as everywhere else in this package. Every function takes a bar index
`i` and reads candles `0..i` only. A detector that peeked one bar ahead would
make every strategy above it look better than it is, and it would look entirely
normal doing so.

THE UNDEFINED VALUES ARE THE POINT. The sources are rigorous about what they
never quantified, and those gaps are load-bearing:

    "displacement"        the gate on every trade in the AwakeFX method,
                          and no numeric threshold is given in eight lessons
    "relative equal"      ICT: "I'm not going to tell you that"
    "significant delta"   the whole absorption signal, judged by eye
    "larger than the
     surrounding ranges"  the immediate rebalance, never quantified

Filling those in silently would be the worst outcome available: the strategy
would look mechanical while resting on a number nobody stated. So each one is a
module constant, named, defaulted, and documented as *our* choice rather than
the source's. Change one here and every strategy built on it changes its mind
consistently — and a backtest that is sensitive to the change has told you the
edge was in the constant, not in the method.

WHAT IS NOT HERE, and cannot be. The Order Flow Bootcamp's setups — absorption,
and the confirmation half of the low volume node — need the aggressor side of
every print: delta by price, CVD, footprint, passive orders reloading on a
heatmap. That is tick data with a buy/sell tag, and this app has OHLCV candles.
`low_volume_node` below finds the *location* honestly from candle volume, and
stops there. Inferring absorption from a candle would be inventing the one
signal the source is most insistent you must actually see.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .indicators import Indicators


# ---------------------------------------------------------------------------
# The numbers the sources never gave
# ---------------------------------------------------------------------------

#: A displaced move's body must cover at least this much ATR. The AwakeFX
#: series calls displacement "1-3 large decisive candles with minimal overlap"
#: and never quantifies it; 1.5 ATR is a move that is visibly larger than the
#: recent average without being once-a-week rare.
DISPLACEMENT_ATR = 1.5

#: …and each candle in it must be at least this much body rather than wick.
#: "Decisive" means the close held, not that the range was wide.
DISPLACEMENT_BODY_RATIO = 0.5

#: Longest run of candles allowed to count as one displaced move. The source
#: says "1-3 candles"; this is that, stated as a number.
DISPLACEMENT_MAX_BARS = 3

#: How close two highs must be to be "relative equal". ICT declines to give
#: this outright — "I'm not going to tell you that" — so 0.15 ATR is ours:
#: tight enough that the two levels are one pool of stops, loose enough to
#: survive a tick of spread.
EQUAL_TOLERANCE_ATR = 0.15

#: How far beyond a level price must trade to have swept it. Below this it is
#: noise touching the level rather than running the stops behind it.
SWEEP_MIN_ATR = 0.05

#: …and how many bars it has to close back inside. A sweep that takes a week to
#: come back is a breakout that failed later, which is a different trade.
SWEEP_REENTRY_BARS = 3

#: An immediate rebalance candle must be this many times the recent average
#: range. Lecture 17 says only "larger than the surrounding ranges".
REBALANCE_SIZE_MULTIPLE = 1.8

#: Bars of context for "surrounding".
REBALANCE_LOOKBACK = 20

#: Swing pivot half-width, matching Indicators.swing_high/low's default. No
#: source in the vault defines a swing high anywhere, in twenty lectures.
SWING_SPAN = 3

#: Price buckets in the volume profile used to find low volume nodes.
PROFILE_BUCKETS = 40

#: A bucket is a low volume node if it holds less than this share of the
#: busiest bucket's volume.
LVN_MAX_SHARE = 0.30

#: AR(1) deadband and R² floor, from the chart-feature note. A strongly signed
#: coefficient with R² near zero is noise wearing a regime label, and it is
#: exactly the kind of thing a model will narrate as a confident call.
AR1_DEADBAND = 0.02
AR1_MIN_R2 = 0.005


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FairValueGap:
    """
    A three-candle inefficiency. Candle 2 is the imbalance; 1 and 3 bound it.

    `kind` follows the source's vocabulary: BISI when candle 2 closes up (a
    buy-side imbalance leaving sell-side inefficiency), SIBI when it closes
    down. Boundaries are measured from **wicks**, which is the half of the
    convention people most often get backwards — order blocks use bodies.
    """

    kind: str  # 'bisi' | 'sibi'
    low: float
    high: float
    #: Index of the imbalance candle (candle 2).
    index: int

    @property
    def midpoint(self) -> float:
        """Consequent encroachment — never "mean threshold", which is an order block."""
        return (self.low + self.high) / 2

    @property
    def size(self) -> float:
        return self.high - self.low

    def contains(self, price: float) -> bool:
        return self.low <= price <= self.high


@dataclass(frozen=True)
class OrderBlock:
    """
    A run of consecutive same-close candles, measured on **bodies**.

    The anchor is the extreme opening price on the side facing the expected
    move — the highest open of the down-close run for a bullish block. Lecture 7
    is explicit that it is not merely the last candle before the impulse, and
    lecture 20 gives the anchor in one line: "the lowest of a consecutive number
    of up-close candles, the lowest open".
    """

    direction: str  # 'bullish' | 'bearish'
    #: The level price is expected to react at — the change in the state of delivery.
    anchor: float
    low: float
    high: float
    start: int
    end: int

    @property
    def mean_threshold(self) -> float:
        """Midpoint of an order block. Not consequent encroachment."""
        return (self.low + self.high) / 2


@dataclass(frozen=True)
class Sweep:
    """Price traded through a prior extreme and closed back inside."""

    side: str  # 'buy' (a high was taken) | 'sell' (a low was taken)
    level: float
    #: How far beyond the level price reached, in ATR.
    depth_atr: float
    #: Bar on which price closed back inside.
    index: int


@dataclass(frozen=True)
class Displacement:
    """A decisive move: 1-3 large-bodied candles in one direction."""

    direction: str  # 'up' | 'down'
    start: int
    end: int
    #: Combined body, in ATR.
    size_atr: float


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def body_top(ind: Indicators, i: int) -> float:
    return max(ind.opens[i], ind.closes[i])


def body_bottom(ind: Indicators, i: int) -> float:
    return min(ind.opens[i], ind.closes[i])


def is_up(ind: Indicators, i: int) -> bool:
    return ind.closes[i] > ind.opens[i]


def is_down(ind: Indicators, i: int) -> bool:
    return ind.closes[i] < ind.opens[i]


def volume_at(ind: Indicators, i: int) -> float:
    """Volume, or 0.0 where the feed does not supply it (spot gold, some forex)."""
    return float(ind.candles[i].get('volume') or 0.0)


def _atr_at(ind: Indicators, i: int, period: int = 14) -> float | None:
    value = ind.atr(period)[i]
    return value if value else None


# ---------------------------------------------------------------------------
# Fair value gaps
# ---------------------------------------------------------------------------


def fair_value_gap(ind: Indicators, i: int) -> FairValueGap | None:
    """
    The gap completed *at* bar `i`, if bars i-2, i-1, i form one.

    Candle 1 is `i-2`, the imbalance candle is `i-1`, candle 3 is `i`. The gap
    exists when candle 1 and candle 3 do not overlap; the bound is the wick on
    each side. Note this returns the gap only on the bar that completes it —
    `open_gaps` is what you want for gaps still sitting on the chart.
    """
    if i < 2:
        return None

    c1, c3 = i - 2, i

    # Bullish: candle 3's low never reached candle 1's high.
    if ind.lows[c3] > ind.highs[c1]:
        return FairValueGap('bisi', ind.highs[c1], ind.lows[c3], i - 1)

    # Bearish: candle 3's high never reached candle 1's low.
    if ind.highs[c3] < ind.lows[c1]:
        return FairValueGap('sibi', ind.highs[c3], ind.lows[c1], i - 1)

    return None


def open_gaps(
    ind: Indicators, i: int, lookback: int = 60, kind: str | None = None
) -> list[FairValueGap]:
    """
    Gaps formed within `lookback` bars that price has not yet filled, newest first.

    "Filled" is deliberately strict: a gap counts as consumed once any later bar
    has traded through its far edge. A gap price merely poked into is still open,
    which is the whole basis of the breakaway-gap trade — the source wants it
    left *partially* open, and treating a one-tick touch as a fill would delete
    exactly the gaps worth trading.
    """
    found: list[FairValueGap] = []
    start = max(2, i - lookback)

    for j in range(i, start - 1, -1):
        gap = fair_value_gap(ind, j)
        if gap is None or (kind and gap.kind != kind):
            continue

        # Any bar after the gap that traded clean through it consumes it.
        consumed = False
        for k in range(j + 1, i + 1):
            if gap.kind == 'bisi' and ind.lows[k] <= gap.low:
                consumed = True
                break
            if gap.kind == 'sibi' and ind.highs[k] >= gap.high:
                consumed = True
                break

        if not consumed:
            found.append(gap)

    return found


# ---------------------------------------------------------------------------
# Order blocks
# ---------------------------------------------------------------------------


def order_block(ind: Indicators, i: int, direction: str, lookback: int = 30) -> OrderBlock | None:
    """
    The order block behind the move that ends at bar `i`.

    Walks back from `i` to the most recent candle closing *against* the intended
    direction, then keeps walking while the candle before it also closes that
    way — the consecutive-candle construction from lecture 7. The block is the
    whole run, measured on bodies; the anchor is the extreme open on the side
    facing the move.

    Returns None when nothing qualifies, which is the common case and is not an
    error: an order block is never an island, and a run of candles with no
    impulse leaving it is just a run of candles.
    """
    if direction not in ('bullish', 'bearish'):
        raise ValueError(f'direction must be bullish or bearish, got {direction!r}')

    against = is_down if direction == 'bullish' else is_up

    # Find the newest candle that closed against the move. Bar `i` itself is
    # excluded: the block has to be *behind* an impulse, and a down-close candle
    # with nothing after it yet has not been left behind by anything.
    end = None
    for j in range(i - 1, max(0, i - lookback) - 1, -1):
        if against(ind, j):
            end = j
            break
    if end is None:
        return None

    # Walk left while the run continues.
    start = end
    while start - 1 >= 0 and against(ind, start - 1):
        start -= 1

    tops = [body_top(ind, j) for j in range(start, end + 1)]
    bottoms = [body_bottom(ind, j) for j in range(start, end + 1)]
    opens = [ind.opens[j] for j in range(start, end + 1)]

    # An order block is never an island unto itself — lecture 7. Price has to
    # have actually left it, or these are just candles that happened to close
    # the same way.
    after = ind.closes[end + 1 : i + 1]
    if direction == 'bullish' and max(after) <= max(tops):
        return None
    if direction == 'bearish' and min(after) >= min(bottoms):
        return None

    # Bullish blocks are made of down-close candles, so the open is the body's
    # top; the anchor is the highest of them. Mirror for bearish.
    anchor = max(opens) if direction == 'bullish' else min(opens)

    return OrderBlock(
        direction=direction,
        anchor=anchor,
        low=min(bottoms),
        high=max(tops),
        start=start,
        end=end,
    )


def order_block_validated(ind: Indicators, block: OrderBlock, i: int) -> bool:
    """
    Has a later candle *closed* beyond the anchor?

    Lecture 6's validation rule, and it is a close rather than a wick on
    purpose: a wick through the opening price is price visiting, a close beyond
    it is the change in the state of delivery actually happening.

    Note this is already true of anything `order_block` returns, and not by
    accident: on a run of same-close candles the extreme open *is* the extreme
    body edge, so "price left the block" and "a candle closed beyond the anchor"
    are one statement. Kept as its own function because it is the source's named
    concept and because a block built some other way would still need checking.
    """
    for j in range(block.end + 1, i + 1):
        if block.direction == 'bullish' and ind.closes[j] > block.anchor:
            return True
        if block.direction == 'bearish' and ind.closes[j] < block.anchor:
            return True
    return False


# ---------------------------------------------------------------------------
# Displacement
# ---------------------------------------------------------------------------


def displacement(ind: Indicators, i: int) -> Displacement | None:
    """
    A decisive 1-3 candle move ending at bar `i`.

    Both halves of "large decisive candles" are tested: the run's combined body
    must cover DISPLACEMENT_ATR of ATR, and every candle in it must be mostly
    body rather than wick. A wide bar that closed in the middle of its range is
    a fight, not displacement, and the distinction is what the gate exists for.
    """
    atr = _atr_at(ind, i)
    if atr is None:
        return None

    for bars in range(1, DISPLACEMENT_MAX_BARS + 1):
        start = i - bars + 1
        if start < 0:
            continue

        span = range(start, i + 1)
        if all(is_up(ind, j) for j in span):
            direction = 'up'
        elif all(is_down(ind, j) for j in span):
            direction = 'down'
        else:
            continue

        # Every candle decisive on its own terms.
        decisive = True
        for j in span:
            candle_range = ind.highs[j] - ind.lows[j]
            body = abs(ind.closes[j] - ind.opens[j])
            if candle_range <= 0 or body / candle_range < DISPLACEMENT_BODY_RATIO:
                decisive = False
                break
        if not decisive:
            continue

        combined = abs(ind.closes[i] - ind.opens[start])
        if combined >= DISPLACEMENT_ATR * atr:
            return Displacement(direction, start, i, combined / atr)

    return None


# ---------------------------------------------------------------------------
# Liquidity: relative equals and sweeps
# ---------------------------------------------------------------------------


def relative_equal_highs(ind: Indicators, i: int, lookback: int = 40) -> float | None:
    """
    Two swing highs close enough together to be one pool of stops.

    ICT's qualifier is that the later one sits slightly *lower* — the pool is
    what price is reaching for, and a higher second high would already have
    taken it. Tolerance is ours; see EQUAL_TOLERANCE_ATR.
    """
    atr = _atr_at(ind, i)
    if atr is None:
        return None

    pivots = _swing_highs(ind, i, lookback)
    for a in range(len(pivots) - 1):
        first, second = pivots[a], pivots[a + 1]
        if abs(first[1] - second[1]) <= EQUAL_TOLERANCE_ATR * atr and second[1] <= first[1]:
            return max(first[1], second[1])
    return None


def relative_equal_lows(ind: Indicators, i: int, lookback: int = 40) -> float | None:
    atr = _atr_at(ind, i)
    if atr is None:
        return None

    pivots = _swing_lows(ind, i, lookback)
    for a in range(len(pivots) - 1):
        first, second = pivots[a], pivots[a + 1]
        if abs(first[1] - second[1]) <= EQUAL_TOLERANCE_ATR * atr and second[1] >= first[1]:
            return min(first[1], second[1])
    return None


def swing_highs(ind: Indicators, i: int, lookback: int = 40) -> list[tuple[int, float]]:
    """
    Confirmed swing highs at or before `i`, newest first, as (index, price).

    The public face of `_swing_highs`, which the detectors in this module have
    always used privately. A read outside this file wants the same pivots those
    detectors agree on — two definitions of "swing high" in one codebase is how
    a dial and the strategy it is supposed to describe end up disagreeing.
    """
    return _swing_highs(ind, i, lookback)


def swing_lows(ind: Indicators, i: int, lookback: int = 40) -> list[tuple[int, float]]:
    """Confirmed swing lows at or before `i`, newest first, as (index, price)."""
    return _swing_lows(ind, i, lookback)


def _swing_highs(ind: Indicators, i: int, lookback: int) -> list[tuple[int, float]]:
    """Confirmed swing highs at or before `i`, newest first."""
    out = []
    start = max(SWING_SPAN, i - lookback)
    for j in range(i - SWING_SPAN, start - 1, -1):
        window = ind.highs[j - SWING_SPAN : j + SWING_SPAN + 1]
        if window and ind.highs[j] == max(window):
            out.append((j, ind.highs[j]))
    return out


def _swing_lows(ind: Indicators, i: int, lookback: int) -> list[tuple[int, float]]:
    out = []
    start = max(SWING_SPAN, i - lookback)
    for j in range(i - SWING_SPAN, start - 1, -1):
        window = ind.lows[j - SWING_SPAN : j + SWING_SPAN + 1]
        if window and ind.lows[j] == min(window):
            out.append((j, ind.lows[j]))
    return out


def sweep(ind: Indicators, i: int, lookback: int = 40) -> Sweep | None:
    """
    A prior swing extreme taken and rejected, with price closing back inside by bar `i`.

    This is the entry gate for most of the reversal strategies in the vault, and
    the ordering is what makes it a sweep rather than a break: price must trade
    *through* the level and then close back on the original side within
    SWEEP_REENTRY_BARS. If it closes beyond and stays, the level broke, and
    every one of these strategies says the same thing about that — the idea is
    dead, do not fade it.
    """
    atr = _atr_at(ind, i)
    if atr is None:
        return None

    for back in range(SWEEP_REENTRY_BARS):
        pierce = i - back
        if pierce < 1:
            break

        # Only the extreme pivot counts, not any of the dozen pivots in the
        # window. "Buy side" in the source is a single line drawn on the major
        # swing high — the pool everyone's stops are behind. Accepting any prior
        # pivot turns a sweep into "price came back down a bit", which fires on
        # roughly half of all bars and gates nothing.
        highs = _swing_highs(ind, pierce - 1, lookback)
        if highs:
            level = max(level for _, level in highs)
            depth = ind.highs[pierce] - level
            if depth >= SWEEP_MIN_ATR * atr and ind.closes[i] < level:
                return Sweep('buy', level, depth / atr, i)

        lows = _swing_lows(ind, pierce - 1, lookback)
        if lows:
            level = min(level for _, level in lows)
            depth = level - ind.lows[pierce]
            if depth >= SWEEP_MIN_ATR * atr and ind.closes[i] > level:
                return Sweep('sell', level, depth / atr, i)

    return None


# ---------------------------------------------------------------------------
# Market structure
# ---------------------------------------------------------------------------


def structure_shift(ind: Indicators, i: int, lookback: int = 40) -> str | None:
    """
    Did bar `i` break structure, and with the trend or against it?

    Returns 'bullish-mss', 'bearish-mss', 'bullish-bos', 'bearish-bos', or None.

    The distinction is the whole of AwakeFX lesson 1 and it is not cosmetic: the
    same event — a swing broken — means continuation when it goes with the
    trend and reversal when it goes against it, and the reversal strategies want
    only the second. Trend is read off the EMA stack rather than a hand-drawn
    line, because a trendline is not a number.
    """
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    if fast is None or slow is None:
        return None

    uptrend = fast > slow
    highs = _swing_highs(ind, i - 1, lookback)
    lows = _swing_lows(ind, i - 1, lookback)

    if highs and ind.closes[i] > highs[0][1]:
        return 'bullish-bos' if uptrend else 'bullish-mss'

    if lows and ind.closes[i] < lows[0][1]:
        return 'bearish-bos' if not uptrend else 'bearish-mss'

    return None


# ---------------------------------------------------------------------------
# Volume imbalance and immediate rebalance
# ---------------------------------------------------------------------------


def volume_imbalance(ind: Indicators, i: int) -> tuple[float, float] | None:
    """
    Two adjacent candles whose **bodies** do not touch. Returns (low, high).

    Lecture 16 gives the tightest definition in the series and two parts of it
    are counter-intuitive: the candles' directions are irrelevant, and a wick
    overlapping does *not* negate it. Only the bodies are consulted.
    """
    if i < 1:
        return None

    prev_top, prev_bottom = body_top(ind, i - 1), body_bottom(ind, i - 1)
    top, bottom = body_top(ind, i), body_bottom(ind, i)

    if bottom > prev_top:
        return (prev_top, bottom)
    if top < prev_bottom:
        return (top, prev_bottom)
    return None


def immediate_rebalance(ind: Indicators, i: int) -> str | None:
    """
    An oversized candle whose *very next* candle traded back to its origin.

    Returns 'bearish' or 'bullish' — the direction the signal points, which is
    the direction of the oversized candle. This is a continuation read and the
    source is emphatic that it is not a reversal, however much the shape looks
    like one in classic candlestick literature.

    The one-candle validity window is the rule that makes it mechanical: bar
    `i-1` is oversized and bar `i` must be the one that returns. A rebalance
    three bars later is a different event.
    """
    if i < REBALANCE_LOOKBACK + 1:
        return None

    big = i - 1
    ranges = [ind.highs[j] - ind.lows[j] for j in range(big - REBALANCE_LOOKBACK, big)]
    average = sum(ranges) / len(ranges) if ranges else 0.0
    if average <= 0:
        return None

    big_range = ind.highs[big] - ind.lows[big]
    if big_range < REBALANCE_SIZE_MULTIPLE * average:
        return None

    # Bearish: a large down-close candle, and the next bar traded back up to
    # touch its low.
    if is_down(ind, big) and ind.highs[i] >= ind.lows[big]:
        return 'bearish'

    if is_up(ind, big) and ind.lows[i] <= ind.highs[big]:
        return 'bullish'

    return None


# ---------------------------------------------------------------------------
# Volume profile — location only
# ---------------------------------------------------------------------------


def low_volume_nodes(
    ind: Indicators, i: int, lookback: int = 120
) -> list[tuple[float, float]]:
    """
    Price bands where little volume transacted, newest window, as (low, high).

    This is the honest half of the bootcamp's LVN setup. A low volume node is a
    *location*, and a location is computable from candles: bucket the recent
    range, spread each bar's volume across the buckets it covered, and return
    the bands holding less than LVN_MAX_SHARE of the busiest one.

    What is deliberately absent is the confirmation half — passive orders
    reloading, orders failing to fill, absorption inside the node. All of it
    needs the aggressor side of individual prints, and candles do not carry it.
    The source is clear that the location alone is not a trade, so this returns
    a location and says nothing about direction.

    Returns [] when the feed supplies no volume, which is normal for spot gold
    and several forex sources — an empty list rather than a profile built out of
    zeros that would look like a reading.
    """
    start = max(0, i - lookback + 1)
    volumes = [volume_at(ind, j) for j in range(start, i + 1)]
    if sum(volumes) <= 0:
        return []

    top = max(ind.highs[start : i + 1])
    bottom = min(ind.lows[start : i + 1])
    if top <= bottom:
        return []

    width = (top - bottom) / PROFILE_BUCKETS
    buckets = [0.0] * PROFILE_BUCKETS

    for offset, j in enumerate(range(start, i + 1)):
        bar_volume = volumes[offset]
        if bar_volume <= 0:
            continue
        low_bucket = int((ind.lows[j] - bottom) / width)
        high_bucket = int((ind.highs[j] - bottom) / width)
        low_bucket = min(max(low_bucket, 0), PROFILE_BUCKETS - 1)
        high_bucket = min(max(high_bucket, 0), PROFILE_BUCKETS - 1)
        touched = high_bucket - low_bucket + 1
        share = bar_volume / touched
        for b in range(low_bucket, high_bucket + 1):
            buckets[b] += share

    busiest = max(buckets)
    if busiest <= 0:
        return []

    # Merge adjacent thin buckets into bands — a node is a region, not a line.
    nodes: list[tuple[float, float]] = []
    run_start = None
    for b, volume in enumerate(buckets):
        thin = volume < LVN_MAX_SHARE * busiest
        if thin and run_start is None:
            run_start = b
        elif not thin and run_start is not None:
            nodes.append((bottom + run_start * width, bottom + b * width))
            run_start = None
    if run_start is not None:
        nodes.append((bottom + run_start * width, top))

    return nodes


# ---------------------------------------------------------------------------
# VWAP and the value area
# ---------------------------------------------------------------------------


def vwap_bands(
    ind: Indicators, i: int, lookback: int = 120, sigmas: float = 1.0
) -> tuple[float, float, float] | None:
    """
    Rolling VWAP and its volume-weighted deviation bands, as (lower, vwap, upper).

    The source anchors this to the session. A session anchor needs to know where
    the session starts, which needs the instrument's trading hours; this package
    replays crypto, forex and futures from one candle array and has no calendar.
    A rolling window is the honest substitute and the difference is real — say
    so when reporting it, rather than calling a rolling VWAP a session VWAP.

    Returns None where the feed carries no volume, since a VWAP without volume
    is just a moving average wearing the wrong name.
    """
    start = max(0, i - lookback + 1)
    weights = [volume_at(ind, j) for j in range(start, i + 1)]
    total = sum(weights)
    if total <= 0:
        return None

    typical = [
        (ind.highs[j] + ind.lows[j] + ind.closes[j]) / 3 for j in range(start, i + 1)
    ]
    vwap = sum(p * w for p, w in zip(typical, weights)) / total
    variance = sum(w * (p - vwap) ** 2 for p, w in zip(typical, weights)) / total
    sigma = math.sqrt(variance) if variance > 0 else 0.0

    return (vwap - sigmas * sigma, vwap, vwap + sigmas * sigma)


def condition(ind: Indicators, i: int, confirm: int = 3) -> str:
    """
    The chart-state classifier: discovery_up, discovery_down, balanced, or no_clear_condition.

    `no_clear_condition` is a first-class answer and in practice the most common
    one, which is correct. Forcing a three-way classification when the honest
    answer is "unclear" is how bad trades get manufactured — the source is blunt
    about it and the feature note repeats it.

    The ordering discipline this exists to serve: the condition is established
    *before* any setup is evaluated. Touching a band is not a signal; the band
    is an entry location only once the condition is already known.
    """
    if i < confirm:
        return 'no_clear_condition'

    recent = range(i - confirm + 1, i + 1)
    bands = [vwap_bands(ind, j) for j in recent]
    if any(b is None for b in bands):
        return 'no_clear_condition'

    closes = [ind.closes[j] for j in recent]
    above = all(c > b[2] for c, b in zip(closes, bands))
    below = all(c < b[0] for c, b in zip(closes, bands))

    if above:
        gaps = [c - b[2] for c, b in zip(closes, bands)]
        if gaps[-1] > gaps[0]:
            return 'discovery_up'
    if below:
        gaps = [b[0] - c for c, b in zip(closes, bands)]
        if gaps[-1] > gaps[0]:
            return 'discovery_down'

    inside = all(b[0] < c < b[2] for c, b in zip(closes, bands))
    if inside:
        window = range(max(0, i - 20), i + 1)
        touched_high = any(
            (b := vwap_bands(ind, j)) and ind.highs[j] >= b[2] for j in window
        )
        touched_low = any(
            (b := vwap_bands(ind, j)) and ind.lows[j] <= b[0] for j in window
        )
        if touched_high and touched_low:
            return 'balanced'

    return 'no_clear_condition'


def rejection(ind: Indicators, i: int) -> str | None:
    """
    A band probed and refused: wick beyond, body closes back inside, next candle away.

    Returns 'upper' or 'lower' — which band was rejected — or None. Called on
    bar `i` meaning bar `i-1` did the probing and `i` is the confirmation, so
    nothing here reads a bar that had not closed.
    """
    if i < 1:
        return None

    bands = vwap_bands(ind, i - 1)
    if bands is None:
        return None
    lower, _, upper = bands

    probe = i - 1
    if ind.highs[probe] > upper and ind.closes[probe] < upper and ind.closes[i] < ind.closes[probe]:
        return 'upper'
    if ind.lows[probe] < lower and ind.closes[probe] > lower and ind.closes[i] > ind.closes[probe]:
        return 'lower'
    return None


# ---------------------------------------------------------------------------
# Regime
# ---------------------------------------------------------------------------


def ar1(ind: Indicators, i: int, window: int = 120) -> tuple[float, float] | None:
    """
    Fit `r_t = w · r_{t-1} + b` on log returns. Returns (w, r_squared).

    The sign of w is the cheapest regime read available: positive is momentum,
    negative is mean reversion. It is one number, nearly free, and it decides
    which family of setup is even appropriate — which is why the feature note
    calls it the best single feature to build if you build nothing else.
    """
    start = max(1, i - window + 1)
    returns = []
    for j in range(start, i + 1):
        previous, current = ind.closes[j - 1], ind.closes[j]
        if previous > 0 and current > 0:
            returns.append(math.log(current / previous))

    if len(returns) < 20:
        return None

    x, y = returns[:-1], returns[1:]
    n = len(x)
    mean_x, mean_y = sum(x) / n, sum(y) / n

    sxx = sum((v - mean_x) ** 2 for v in x)
    if sxx <= 0:
        return None

    w = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y)) / sxx
    intercept = mean_y - w * mean_x

    residual = sum((b - (w * a + intercept)) ** 2 for a, b in zip(x, y))
    total = sum((b - mean_y) ** 2 for b in y)
    r2 = 1 - residual / total if total > 0 else 0.0

    return (w, r2)


def ar1_label(ind: Indicators, i: int, window: int = 120) -> str:
    """'momentum', 'mean_reverting', or 'neutral' — and neutral means no trade."""
    fitted = ar1(ind, i, window)
    if fitted is None:
        return 'neutral'

    w, r2 = fitted
    if r2 < AR1_MIN_R2 or abs(w) < AR1_DEADBAND:
        return 'neutral'
    return 'momentum' if w > 0 else 'mean_reverting'
