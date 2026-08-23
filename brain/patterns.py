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

WHAT THE CANDLES CANNOT GIVE YOU. The Order Flow Bootcamp's setups — absorption,
and the confirmation half of the low volume node — want the aggressor side of
every print: delta by price, CVD, footprint, passive orders reloading on a
heatmap. That is tick data with a buy/sell tag, and this app has OHLCV candles.

`low_volume_nodes` finds the *location* honestly from candle volume and stops
there. `bar_delta` and `cvd` below go one step further and estimate the split
from where each bar closed inside its own range — and they are named `_proxy`
in every docstring for a reason. A candle-derived delta is a guess with a
formula attached; it is good enough to rank bars against each other and it is
not the footprint. Read anything built on it as "the shape was there", never as
"the aggression was there".

THE CLOCK. Candles carry a UTC open time, so the session-timed strategies —
the opening range, first presentation, Power Three, the macro windows — are
computable, and `calendar` below turns those stamps into New York wall-clock
minutes. Two honest limits: the US daylight-saving rule is applied as it has
stood since 2007 to every year including earlier ones, and a series with no
`time` key (or a synthetic one) simply reports no calendar, which makes every
session strategy stand aside rather than fire on a made-up clock.
"""

from __future__ import annotations

import bisect
import math
from datetime import datetime, timedelta, timezone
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

#: A rejection block's wick must be at least this many times its own body, and
#: at least REJECTION_WICK_ATR of ATR. Episode 4 says only "the candle with the
#: longest wick" and never says longer than what — so this is ours. Without a
#: floor, every candle is the longest-wicked candle of some window.
REJECTION_WICK_BODY_RATIO = 1.0
REJECTION_WICK_ATR = 0.30

#: How far a set of pivots may sit off a straight line and still be the diagonal
#: a retail trader would have drawn. Lecture 20 says "line up perfectly or near
#: perfectly" and stops there. Measured as the worst residual, in ATR.
TRENDLINE_TOLERANCE_ATR = 0.25

#: …and how many pivots it takes before a line exists at all. Two points always
#: fit a line perfectly, which is why two points are never a trendline.
TRENDLINE_MIN_POINTS = 3

#: Share of profile volume inside the value area. Not from the vault — this is
#: the standard 70% market-profile convention, named here so it is visible.
VALUE_AREA_SHARE = 0.70

#: How far apart two opening gaps may sit and still be "in close proximity" for
#: an Event Horizon, in ATR. Lecture 16 declines to quantify it.
EVENT_HORIZON_MAX_SPAN_ATR = 12.0

#: …and how far back opening gaps stay eligible for one. This number *is* the
#: source's: 60 days, stated as the answer to how long to keep them.
EVENT_HORIZON_LOOKBACK_DAYS = 60

#: The macro window: ten minutes either side of the top of the hour, New York.
#: From the source, exactly.
MACRO_BEFORE_MIN = 10
MACRO_AFTER_MIN = 10

#: New York regular trading hours, as minutes since NY midnight.
NY_OPEN_MIN = 9 * 60 + 30       # 09:30
NY_OPENING_RANGE_END = 10 * 60  # 10:00 — thirty minutes, "never fifteen"
NY_CARRY_END_MIN = 15 * 60 + 45 # 15:45, the first-presentation cutoff
NY_CLOSE_MIN = 16 * 60          # 16:00
NY_PREMARKET_START_MIN = 7 * 60 # 07:00 — as far back as Power Three looks

#: An opening range gap has to be worth trading, and the source's floor is "30
#: handles" on NQ — a number it says explicitly does not transfer to other
#: instruments. Restated in ATR so it means the same thing on gold and on BTC.
OPENING_GAP_MIN_ATR = 1.5


#: How many bar-indexed readings are held at once, across all detectors. The
#: replay walks the series forward and only ever asks about the recent past, so
#: a bound costs nothing and keeps a five-year 5-minute run from holding a
#: quarter of a million answers per detector in memory at the same time.
CACHE_LIMIT = 8192


def _series_cached(ind: Indicators, key: tuple, build):
    """
    Memoise something computed once for the whole series — a calendar, a pivot
    list, a delta series. These are a handful of large objects, they are what
    the per-bar readers are built out of, and they are never evicted.
    """
    return ind._memo(key, build)


def _cached(ind: Indicators, key: tuple, build):
    """
    Memoise one bar's reading, in a bounded store.

    The profile, VWAP and gap readers are O(lookback) each and several
    strategies ask for the same bar's answer in the same pass — `condition`
    alone asks `vwap_bands` two dozen times for one bar. Without this, a
    28-system replay spends most of its time recomputing answers it already had.

    The cache hangs off the Indicators instance, so a truncated history is a
    different object with a different cache, and the no-look-ahead tests still
    compare two genuinely independent computations. Eviction cannot change an
    answer; it only means paying for it again.
    """
    store = getattr(ind, '_pattern_cache', None)
    if store is None:
        store = {}
        ind._pattern_cache = store

    if key in store:
        return store[key]

    if len(store) >= CACHE_LIMIT:
        # Dicts keep insertion order, and the replay only walks forward, so the
        # oldest half is the half nothing will ask for again.
        for stale in list(store)[: CACHE_LIMIT // 2]:
            del store[stale]

    store[key] = build()
    return store[key]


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
    return _cached(ind, ('open_gaps', i, lookback, kind), lambda: _open_gaps(ind, i, lookback, kind))


#: How far ahead a gap's life is worked out in the one-pass table below. Any
#: `open_gaps` call with a longer lookback than this falls back to walking the
#: bars, so raising a caller's lookback can cost speed but can never cost
#: correctness.
GAP_HORIZON = 64


def _gap_table(ind: Indicators) -> list[tuple[FairValueGap, int] | None]:
    """
    Every gap in the series, with the bar that consumed it.

    One pass, cached. `open_gaps` was asking the same question of the same bars
    once per lookback per strategy per bar — "did anything between here and now
    trade through this gap" — and answering it by walking the bars every time.
    The answer does not depend on where you are standing: a gap is consumed at
    one specific bar, and that bar can be found once.

    The forward walk is capped at GAP_HORIZON. A gap still open that far out is
    recorded as never consumed, which is exact for every question inside the
    horizon and is why the fallback above exists for questions outside it.
    """

    def build():
        table: list[tuple[FairValueGap, int] | None] = [None] * ind.n
        for j in range(2, ind.n):
            gap = fair_value_gap(ind, j)
            if gap is None:
                continue

            consumed = ind.n  # never, as far as this table looks
            for k in range(j + 1, min(j + GAP_HORIZON + 1, ind.n)):
                if gap.kind == 'bisi' and ind.lows[k] <= gap.low:
                    consumed = k
                    break
                if gap.kind == 'sibi' and ind.highs[k] >= gap.high:
                    consumed = k
                    break

            table[j] = (gap, consumed)
        return table

    return _series_cached(ind, ('gap_table',), build)


def _open_gaps(
    ind: Indicators, i: int, lookback: int, kind: str | None
) -> list[FairValueGap]:
    start = max(2, i - lookback)

    if lookback > GAP_HORIZON:
        return _open_gaps_walked(ind, i, start, kind)

    found: list[FairValueGap] = []
    table = _gap_table(ind)

    for j in range(i, start - 1, -1):
        entry = table[j]
        if entry is None:
            continue
        gap, consumed = entry
        if kind and gap.kind != kind:
            continue
        # Consumed *at or before* now means it is not on the chart any more.
        if consumed <= i:
            continue
        found.append(gap)

    return found


def _open_gaps_walked(
    ind: Indicators, i: int, start: int, kind: str | None
) -> list[FairValueGap]:
    """The original walk, for lookbacks past the table's horizon."""
    found: list[FairValueGap] = []

    for j in range(i, start - 1, -1):
        gap = fair_value_gap(ind, j)
        if gap is None or (kind and gap.kind != kind):
            continue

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

    return _cached(
        ind, ('order_block', i, direction, lookback),
        lambda: _order_block(ind, i, direction, lookback),
    )


def _order_block(ind: Indicators, i: int, direction: str, lookback: int) -> OrderBlock | None:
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


def _pivots(ind: Indicators, side: str) -> list[int]:
    """
    Every index in the series that is a confirmed pivot, ascending.

    Whether bar j is a pivot depends only on the SWING_SPAN bars either side of
    it, never on where you are standing when you ask — so the test is run once
    per series instead of once per bar per lookback. The callers below are what
    enforce causality, by never returning a pivot later than `i - SWING_SPAN`;
    that bound is what stops a pivot being reported before the bars that
    confirm it have printed.
    """

    def build():
        values = ind.highs if side == 'high' else ind.lows
        pick = max if side == 'high' else min
        return [
            j
            for j in range(SWING_SPAN, ind.n - SWING_SPAN)
            if values[j] == pick(values[j - SWING_SPAN : j + SWING_SPAN + 1])
        ]

    return _series_cached(ind, ('pivots', side), build)


def _pivots_in(ind: Indicators, side: str, i: int, lookback: int) -> list[tuple[int, float]]:
    """
    Confirmed pivots in `[i - lookback, i - SWING_SPAN]`, newest first.

    Sliced by binary search rather than filtered. The pivot list covers the
    whole series and a 70,000-bar series has thousands of them; walking all of
    them to keep the forty in the window turns the cheapest call in the module
    into the most expensive one, on every bar, for every strategy that asks.
    """
    values = ind.highs if side == 'high' else ind.lows
    start = max(SWING_SPAN, i - lookback)
    newest = i - SWING_SPAN
    if newest < start:
        return []

    found = _pivots(ind, side)
    left = bisect.bisect_left(found, start)
    right = bisect.bisect_right(found, newest)
    return [(j, values[j]) for j in reversed(found[left:right])]


def _swing_highs(ind: Indicators, i: int, lookback: int) -> list[tuple[int, float]]:
    """Confirmed swing highs at or before `i`, newest first."""
    return _pivots_in(ind, 'high', i, lookback)


def _swing_lows(ind: Indicators, i: int, lookback: int) -> list[tuple[int, float]]:
    return _pivots_in(ind, 'low', i, lookback)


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
    return _cached(ind, ('sweep', i, lookback), lambda: _sweep(ind, i, lookback))


def _sweep(ind: Indicators, i: int, lookback: int) -> Sweep | None:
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
    return _cached(ind, ('mss', i, lookback), lambda: _structure_shift(ind, i, lookback))


def _structure_shift(ind: Indicators, i: int, lookback: int) -> str | None:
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
    return _cached(ind, ('lvn', i, lookback), lambda: _low_volume_nodes(ind, i, lookback))


def _low_volume_nodes(ind: Indicators, i: int, lookback: int) -> list[tuple[float, float]]:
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
    return _cached(
        ind, ('vwap_bands', i, lookback, sigmas), lambda: _vwap_bands(ind, i, lookback, sigmas)
    )


def _vwap_bands(
    ind: Indicators, i: int, lookback: int, sigmas: float
) -> tuple[float, float, float] | None:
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


# ---------------------------------------------------------------------------
# The New York clock
#
# Four strategies in the vault are timed rather than shaped — the opening range
# midgap, the first presentation gap, Power Three and the macro windows — and
# every one of them is stated in New York wall-clock time. Candles carry a UTC
# open time, so that is a conversion rather than a missing input.
#
# The US daylight-saving rule below is the one in force since 2007: forward on
# the second Sunday in March at 07:00 UTC, back on the first Sunday in November
# at 06:00 UTC. It is applied to every year, including years before the rule
# existed, which shifts an hour on pre-2007 candles. Said out loud because a
# silent hour is exactly the kind of error that makes a session strategy look
# like it works.
# ---------------------------------------------------------------------------


def _ny_offset_hours(stamp_ms: int) -> int:
    """-4 during US daylight time, -5 otherwise."""
    day = datetime.fromtimestamp(stamp_ms / 1000, tz=timezone.utc)
    year = day.year

    # The first Sunday on or after March 8th is the second Sunday in March.
    march = datetime(year, 3, 8, 7, tzinfo=timezone.utc)
    starts = march + timedelta(days=(6 - march.weekday()) % 7)

    november = datetime(year, 11, 1, 6, tzinfo=timezone.utc)
    ends = november + timedelta(days=(6 - november.weekday()) % 7)

    return -4 if starts <= day < ends else -5


def calendar(ind: Indicators) -> list[tuple[int, int, int]] | None:
    """
    Every bar's New York wall clock, as (day ordinal, minutes past midnight, weekday).

    One pass over the series, cached, because the alternative is a timezone
    conversion inside the innermost loop of a 70,000-bar replay.

    Returns None — not a guessed clock — when the series carries no usable
    `time`. Everything timed then stands aside, which is the only honest
    outcome: a session strategy on a series with no sessions is not a strategy.
    """

    def build():
        stamps = [c.get('time') for c in ind.candles]
        if not stamps or any(not isinstance(t, (int, float)) or t <= 0 for t in stamps):
            return None

        out = []
        for stamp in stamps:
            local = datetime.fromtimestamp(
                stamp / 1000, tz=timezone.utc
            ) + timedelta(hours=_ny_offset_hours(int(stamp)))
            out.append((local.toordinal(), local.hour * 60 + local.minute, local.weekday()))
        return out

    return _series_cached(ind, ('calendar',), build)


def ny_clock(ind: Indicators, i: int) -> tuple[int, int, int] | None:
    """One bar's (day ordinal, minutes past NY midnight, weekday), or None."""
    days = calendar(ind)
    if days is None or not (0 <= i < len(days)):
        return None
    return days[i]


def bar_minutes(ind: Indicators) -> int | None:
    """
    How many minutes one bar covers, read off the series rather than declared.

    The mode of the gaps, not the mean: a weekend or a data outage would drag an
    average badly, and the answer only has to be right about the ordinary bar.
    """

    def build():
        stamps = [c.get('time') for c in ind.candles[:400]]
        gaps: dict[int, int] = {}
        for a, b in zip(stamps, stamps[1:]):
            if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
                return None
            step = int((b - a) // 60_000)
            if step > 0:
                gaps[step] = gaps.get(step, 0) + 1
        if not gaps:
            return None
        return max(gaps.items(), key=lambda kv: kv[1])[0]

    return _series_cached(ind, ('bar_minutes',), build)


def day_starts(ind: Indicators) -> list[int]:
    """Index of the first bar of each New York calendar day, ascending."""

    def build():
        days = calendar(ind)
        if days is None:
            return []
        starts, seen = [], None
        for index, (ordinal, _, _) in enumerate(days):
            if ordinal != seen:
                starts.append(index)
                seen = ordinal
        return starts

    return _series_cached(ind, ('day_starts',), build)


def in_macro_window(ind: Indicators, i: int) -> bool:
    """
    Is bar `i` inside a macro — HH:50 to HH+1:10, New York?

    A timing filter rather than a setup, which is what the source calls it. A
    bar counts when the twenty minutes and the bar's own span overlap at all,
    since a 5-minute bar opening at 09:50 is inside the window whether or not
    its open stamp is.

    Coarse series answer False everywhere rather than True everywhere. Above
    15 minutes every bar of every hour would touch some macro, and a filter that
    admits everything is not a filter — it is a strategy quietly losing its
    only gate. The source trades this on 1m and 5m.
    """
    clock = ny_clock(ind, i)
    step = bar_minutes(ind)
    if clock is None or not step or step > 15:
        return False

    # Minutes past the hour that this bar covers, allowed to run past 60.
    first = clock[1] % 60
    last = first + step - 1
    return last >= 60 - MACRO_BEFORE_MIN or first < MACRO_AFTER_MIN


def session_bars(ind: Indicators, i: int, start_min: int, end_min: int) -> list[int]:
    """
    Bar indices of the current NY day between two wall-clock minutes, up to `i`.

    Bounded below by the day `i` is in, so nothing here can read yesterday, and
    bounded above by `i`, so nothing can read forward.
    """
    days = calendar(ind)
    if days is None:
        return []

    ordinal = days[i][0]
    out = []
    for j in range(i, -1, -1):
        if days[j][0] != ordinal:
            break
        if start_min <= days[j][1] < end_min:
            out.append(j)
    out.reverse()
    return out


def opening_gaps(ind: Indicators, i: int, lookback_days: int = EVENT_HORIZON_LOOKBACK_DAYS):
    """
    New Day and New Week Opening Gaps behind bar `i`, newest first, as (low, high, kind).

    An opening gap is the range between one day's last traded price and the next
    day's first — the distance the market moved while it was shut. `kind` is
    'nwog' when the boundary is a weekend and 'ndog' otherwise, which is the
    distinction lecture 16 draws when pairing them.

    Zero-width gaps are dropped: crypto trades straight through the boundary, so
    most of its "gaps" are one price to the same price, and a zero-width level
    is not a level.
    """
    days = calendar(ind)
    if days is None:
        return []

    def build():
        found = []
        for start in reversed(day_starts(ind)):
            if start == 0 or start > i:
                continue
            if days[i][0] - days[start][0] > lookback_days:
                break
            close, open_ = ind.closes[start - 1], ind.opens[start]
            if close == open_:
                continue
            # A Monday open after a Friday close is the week's gap, not a day's.
            kind = 'nwog' if days[start][2] < days[start - 1][2] else 'ndog'
            found.append((min(close, open_), max(close, open_), kind))
        return found

    return _cached(ind, ('opening_gaps', i, lookback_days), build)


def event_horizon(ind: Indicators, i: int) -> tuple[float, float, float] | None:
    """
    The gray pool: the middle quadrants between two opening gaps, as (low, mid, high).

    Lecture 16's construction — two opening gaps in close proximity, one above
    price and one below, fibbed between. The band returned is the lower-to-upper
    quadrant of that fib, which is the part the bodies are said to be held
    inside; `mid` is the 50% the draw actually points at.

    "Close proximity" is EVENT_HORIZON_MAX_SPAN_ATR and is ours — see the note
    on that constant.
    """
    atr = _atr_at(ind, i)
    if atr is None:
        return None

    close = ind.closes[i]
    gaps = opening_gaps(ind, i)
    if len(gaps) < 2:
        return None

    above = [g for g in gaps if (g[0] + g[1]) / 2 > close]
    below = [g for g in gaps if (g[0] + g[1]) / 2 < close]
    if not above or not below:
        return None

    # The nearest one on each side. Several valid pairings at once is a case the
    # source explicitly leaves open; nearest is a choice, and it is a stated one.
    top = min(above, key=lambda g: (g[0] + g[1]) / 2)
    bottom = max(below, key=lambda g: (g[0] + g[1]) / 2)

    high_mid = (top[0] + top[1]) / 2
    low_mid = (bottom[0] + bottom[1]) / 2
    span = high_mid - low_mid
    if span <= 0 or span > EVENT_HORIZON_MAX_SPAN_ATR * atr:
        return None

    return (low_mid + 0.25 * span, low_mid + 0.5 * span, low_mid + 0.75 * span)


# ---------------------------------------------------------------------------
# Estimated order flow
#
# Everything in this block is a proxy and says so in its own name. The bootcamp
# setups want the aggressor tag on each print; what a candle offers is where it
# closed inside its own range, which correlates with that split and is not it.
# ---------------------------------------------------------------------------


def bar_delta(ind: Indicators, i: int) -> float:
    """
    Signed volume PROXY for one bar: volume scaled by where the bar closed in its range.

    A bar closing on its high returns +volume, on its low -volume, in the middle
    zero. That is the standard candle-derived estimate and it is wrong in the
    one case the absorption setup cares most about — a bar that closed mid-range
    on enormous two-sided aggression reads as nothing at all. Use it to rank
    bars against each other, never to claim a print was a buy.
    """
    return _delta_series(ind)[i]


def _delta_series(ind: Indicators) -> list[float]:
    def build():
        out = []
        for i in range(ind.n):
            span = ind.highs[i] - ind.lows[i]
            volume = volume_at(ind, i)
            if span <= 0 or volume <= 0:
                out.append(0.0)
                continue
            out.append(volume * (2 * (ind.closes[i] - ind.lows[i]) / span - 1))
        return out

    return _series_cached(ind, ('delta',), build)


def cvd(ind: Indicators, i: int) -> float:
    """Cumulative delta PROXY up to and including bar `i`. See `bar_delta`."""

    def build():
        running, out = 0.0, []
        for value in _delta_series(ind):
            running += value
            out.append(running)
        return out

    return _series_cached(ind, ('cvd',), build)[i]


def absorption(ind: Indicators, i: int, window: int = 8) -> str | None:
    """
    One-sided delta across a run of bars that did not move price.

    Returns 'bullish', 'bearish' or None. The inference chain from Day 4, as far
    as candles can carry it:

        heavy aggressive selling  ->  price does not go down  ->  someone
        passive is absorbing it  ->  those sellers are trapped

    Three tests, all of which must hold across `window` bars ending at `i`:

    1. **Delta one-sided.** The proxy delta sums against the eventual direction.
    2. **A batch of prices, not one.** Most of the bars in the window pull the
       same way — the later lesson is emphatic that a single delta outlier is
       not absorption and that from one you can conclude nothing at all.
    3. **No price progress.** The window's low, for the bullish case, never got
       meaningfully below where it started, so the selling bought nothing.

    Plus the CVD divergence the source names: cumulative delta makes a lower low
    while price makes an equal or higher low.

    This is the confirmation half of the method, and the source is equally
    emphatic that absorption alone is not a trade — the opposing aggression has
    to show up too. That gate lives in the strategy, not here.
    """
    if i < window + 1 or not ind.has_volume():
        return None

    atr = _atr_at(ind, i)
    if atr is None:
        return None

    span = range(i - window + 1, i + 1)
    deltas = [bar_delta(ind, j) for j in span]
    total = sum(deltas)
    if total == 0:
        return None

    lows = [ind.lows[j] for j in span]
    highs = [ind.highs[j] for j in span]

    if total < 0:
        # Sellers were aggressive. Did they get anything for it?
        if sum(1 for d in deltas if d < 0) < window * 0.6:
            return None
        if min(lows) < lows[0] - 0.5 * atr:
            return None
        # A CVD lower low against an equal-or-higher price low.
        if cvd(ind, i) >= cvd(ind, i - window):
            return None
        if ind.lows[i] < lows[0] - 0.15 * atr:
            return None
        return 'bullish'

    if sum(1 for d in deltas if d > 0) < window * 0.6:
        return None
    if max(highs) > highs[0] + 0.5 * atr:
        return None
    if cvd(ind, i) <= cvd(ind, i - window):
        return None
    if ind.highs[i] > highs[0] + 0.15 * atr:
        return None
    return 'bearish'


# ---------------------------------------------------------------------------
# Value: the profile's point of control and its edges
# ---------------------------------------------------------------------------


def value_area(
    ind: Indicators, i: int, lookback: int = 120, share: float = VALUE_AREA_SHARE
) -> tuple[float, float, float] | None:
    """
    Where most of the volume transacted, as (value low, point of control, value high).

    Built from the same bucketed profile `low_volume_nodes` uses, grown outward
    from the busiest bucket until `share` of the volume is inside. The balance
    setup wants the point of control as its first target and the far edge as its
    second, and both come from here.

    None where the feed carries no volume — a value area without volume is the
    midpoint of a range wearing a better name.
    """

    def build():
        start = max(0, i - lookback + 1)
        volumes = [volume_at(ind, j) for j in range(start, i + 1)]
        if sum(volumes) <= 0:
            return None

        top = max(ind.highs[start : i + 1])
        bottom = min(ind.lows[start : i + 1])
        if top <= bottom:
            return None

        width = (top - bottom) / PROFILE_BUCKETS
        buckets = [0.0] * PROFILE_BUCKETS

        for offset, j in enumerate(range(start, i + 1)):
            bar_volume = volumes[offset]
            if bar_volume <= 0:
                continue
            low_bucket = min(max(int((ind.lows[j] - bottom) / width), 0), PROFILE_BUCKETS - 1)
            high_bucket = min(max(int((ind.highs[j] - bottom) / width), 0), PROFILE_BUCKETS - 1)
            per = bar_volume / (high_bucket - low_bucket + 1)
            for b in range(low_bucket, high_bucket + 1):
                buckets[b] += per

        poc = max(range(PROFILE_BUCKETS), key=lambda b: buckets[b])
        low_edge = high_edge = poc
        held = buckets[poc]
        want = share * sum(buckets)

        while held < want and (low_edge > 0 or high_edge < PROFILE_BUCKETS - 1):
            down = buckets[low_edge - 1] if low_edge > 0 else -1.0
            up = buckets[high_edge + 1] if high_edge < PROFILE_BUCKETS - 1 else -1.0
            if up >= down:
                high_edge += 1
                held += up
            else:
                low_edge -= 1
                held += down

        return (
            bottom + low_edge * width,
            bottom + (poc + 0.5) * width,
            bottom + (high_edge + 1) * width,
        )

    return _cached(ind, ('value_area', i, lookback, share), build)


# ---------------------------------------------------------------------------
# The PD arrays that were not here yet
#
# A breaker, a mitigation block, a rejection block and a reclaimed order block
# are all the same kind of object: a band of price with a direction it is
# expected to push, a provenance that says why, and a boundary past which the
# premise is gone. One dataclass for all four, because four near-identical ones
# would drift apart within a month.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Zone:
    """A band of price with a reason to hold, and a level that proves it did not."""

    kind: str        # 'breaker' | 'mitigation' | 'rejection' | 'reclaimed'
    direction: str   # 'bullish' | 'bearish' — the way it is expected to push price
    low: float
    high: float
    #: The wick beyond the band. Past this the premise is gone, and it is where
    #: every one of these setups puts its stop.
    extreme: float
    start: int
    end: int

    @property
    def mean_threshold(self) -> float:
        """Midpoint of the bodies. The early warning, not the invalidation."""
        return (self.low + self.high) / 2

    def contains(self, price: float) -> bool:
        return self.low <= price <= self.high


def _run_against(ind: Indicators, end: int, direction: str, limit: int = 6) -> tuple[int, int] | None:
    """
    The run of consecutive candles closing against `direction`, ending at or before `end`.

    The construction shared by every block in the series — "highlight the run,
    not a single candle" — kept in one place so that a breaker and an order
    block agree about what a run is.
    """
    if end < 0:
        return None
    against = is_down if direction == 'bullish' else is_up

    last = None
    for j in range(min(end, ind.n - 1), max(-1, end - limit), -1):
        if against(ind, j):
            last = j
            break
    if last is None:
        return None

    first = last
    while first - 1 >= 0 and first > last - limit and against(ind, first - 1):
        first -= 1
    return (first, last)


def breaker(ind: Indicators, i: int, lookback: int = 60) -> Zone | None:
    """
    Both pools taken, and the run of candles inside the first leg that gets defended.

    Episode 3's construction, in its order. Bearish: a swing high, then a swing
    low, then price takes that high out, then price drops through that low. The
    down-close candles inside the first up move are the breaker — the traders
    who bought the leg that made the high are trapped, and this is where they
    get out at break-even.

    Confirmation is a **wick** past the level, not a close: the source says a
    close is "a nice confluence but not strictly required". That is the opposite
    of `turtle_soup`'s body rule, and mixing the two is the mistake the document
    warns about by name.

    Returns the zone. Whether price has come back to it is the strategy's
    question, not this one's.
    """
    atr = _atr_at(ind, i)
    if atr is None:
        return None

    highs = _swing_highs(ind, i, lookback)
    lows = _swing_lows(ind, i, lookback)
    if not highs or not lows:
        return None

    # -- bearish: the high taken first, then the low ----------------------
    for h_index, h_level in highs:
        later_lows = [(j, level) for j, level in lows if j > h_index]
        if not later_lows:
            continue
        l_index, l_level = max(later_lows, key=lambda pair: pair[0])
        if l_level >= h_level:
            continue

        took_high = next((j for j in range(l_index + 1, i + 1) if ind.highs[j] > h_level), None)
        if took_high is None:
            continue
        if not any(ind.lows[j] < l_level for j in range(took_high + 1, i + 1)):
            continue

        run = _run_against(ind, h_index, 'bearish')
        if run is None:
            continue
        first, last = run
        return Zone(
            'breaker', 'bearish',
            min(body_bottom(ind, j) for j in range(first, last + 1)),
            max(body_top(ind, j) for j in range(first, last + 1)),
            max(ind.highs[first : last + 1]), first, last,
        )

    # -- bullish: the low taken first, then the high ----------------------
    for l_index, l_level in lows:
        later_highs = [(j, level) for j, level in highs if j > l_index]
        if not later_highs:
            continue
        h_index, h_level = max(later_highs, key=lambda pair: pair[0])
        if h_level <= l_level:
            continue

        took_low = next((j for j in range(h_index + 1, i + 1) if ind.lows[j] < l_level), None)
        if took_low is None:
            continue
        if not any(ind.highs[j] > h_level for j in range(took_low + 1, i + 1)):
            continue

        run = _run_against(ind, l_index, 'bullish')
        if run is None:
            continue
        first, last = run
        return Zone(
            'breaker', 'bullish',
            min(body_bottom(ind, j) for j in range(first, last + 1)),
            max(body_top(ind, j) for j in range(first, last + 1)),
            min(ind.lows[first : last + 1]), first, last,
        )

    return None


def overlaps_inefficiency(ind: Indicators, zone: Zone, i: int, lookback: int = 60) -> bool:
    """
    Does a fair value gap or a volume imbalance sit on the same prices as this zone?

    The unicorn — episode 3's "most important confluence" — and the document is
    explicit that a volume imbalance counts the same way as a gap when you are
    looking for the overlap.
    """
    for gap in open_gaps(ind, i, lookback=lookback):
        if gap.low <= zone.high and gap.high >= zone.low:
            return True

    for j in range(max(1, i - lookback), i + 1):
        imbalance = volume_imbalance(ind, j)
        if imbalance and imbalance[0] <= zone.high and imbalance[1] >= zone.low:
            return True

    return False


def mitigation_block(ind: Indicators, i: int, lookback: int = 60) -> Zone | None:
    """
    A swing point price came back for and *failed* to take.

    Episode 2, and one line separates it from `breaker`: a breaker takes the
    liquidity out, a mitigation block fails to. Bearish is a down move, a
    retracement making a swing high, another move down, then an attempt back up
    that does not reach that high, and rejection.

    The block is the candle at the low between the two attempts, measured on
    bodies. Price closing through it is what activates it; the trade is the
    return to it.
    """
    atr = _atr_at(ind, i)
    if atr is None:
        return None

    highs = _swing_highs(ind, i, lookback)
    lows = _swing_lows(ind, i, lookback)

    # -- bearish: a failed attempt at a prior swing high -------------------
    for a in range(len(highs) - 1):
        recent_index, recent_level = highs[a]
        older_index, older_level = highs[a + 1]
        if recent_level >= older_level:
            continue
        # It has to have failed by a visible margin, not by a tick of spread.
        if older_level - recent_level < EQUAL_TOLERANCE_ATR * atr:
            continue

        between = [(j, level) for j, level in lows if older_index < j < recent_index]
        if not between:
            continue
        low_index, _ = min(between, key=lambda pair: pair[1])

        run = _run_against(ind, low_index, 'bearish')
        if run is None:
            continue
        first, last = run
        return Zone(
            'mitigation', 'bearish',
            min(body_bottom(ind, j) for j in range(first, last + 1)),
            max(body_top(ind, j) for j in range(first, last + 1)),
            max(ind.highs[first : last + 1]), first, last,
        )

    # -- bullish: a failed attempt at a prior swing low --------------------
    for a in range(len(lows) - 1):
        recent_index, recent_level = lows[a]
        older_index, older_level = lows[a + 1]
        if recent_level <= older_level:
            continue
        if recent_level - older_level < EQUAL_TOLERANCE_ATR * atr:
            continue

        between = [(j, level) for j, level in highs if older_index < j < recent_index]
        if not between:
            continue
        high_index, _ = max(between, key=lambda pair: pair[1])

        run = _run_against(ind, high_index, 'bullish')
        if run is None:
            continue
        first, last = run
        return Zone(
            'mitigation', 'bullish',
            min(body_bottom(ind, j) for j in range(first, last + 1)),
            max(body_top(ind, j) for j in range(first, last + 1)),
            min(ind.lows[first : last + 1]), first, last,
        )

    return None


def rejection_block(ind: Indicators, i: int, direction: str, lookback: int = 40) -> Zone | None:
    """
    The longest wick at the outside of a move, and the body level beneath it.

    Episode 4's outsider rule is the gate: these live at the very top or bottom
    of a run and never in the middle of a range, so the candle has to own the
    window's extreme — which is what picking the argmax bar enforces. The block
    is the **body**; the wick beyond it is the territory price sweeps into
    before reversing.

    `low`/`high` bound that territory — body edge to wick tip — because that is
    the band the entry is taken inside. How long a wick has to be is ours; see
    REJECTION_WICK_BODY_RATIO.

    Takes a direction rather than picking one, the same way `order_block` does.
    Every window has both a highest and a lowest candle, so a function that
    answered with whichever it tested first would silently hide half of them.

    The extreme is read off a **confirmed pivot**, never off the current bar.
    Taking the running maximum of a window that includes bar `i` would let the
    bar doing the retest redefine the block it is retesting, and the setup could
    never fire.
    """
    if direction not in ('bullish', 'bearish'):
        raise ValueError(f'direction must be bullish or bearish, got {direction!r}')

    atr = _atr_at(ind, i)
    if atr is None:
        return None

    start = max(0, i - lookback + 1)

    if direction == 'bearish':
        pivots = _swing_highs(ind, i, lookback)
        if not pivots:
            return None
        peak = max(pivots, key=lambda pair: pair[1])[0]
        run = [j for j in range(max(start, peak - 2), min(peak + 3, i + 1))]
        if not run:
            return None
        # "The highest candle — specifically the one with the highest open or close."
        block = max(run, key=lambda j: body_top(ind, j))
        top = body_top(ind, block)
        extreme = max(ind.highs[j] for j in run)
        wick = extreme - top
        body = abs(ind.closes[block] - ind.opens[block])
        if wick < REJECTION_WICK_ATR * atr or wick < REJECTION_WICK_BODY_RATIO * body:
            return None
        return Zone('rejection', 'bearish', top, extreme, extreme, run[0], run[-1])

    pivots = _swing_lows(ind, i, lookback)
    if not pivots:
        return None
    trough = min(pivots, key=lambda pair: pair[1])[0]
    run = [j for j in range(max(start, trough - 2), min(trough + 3, i + 1))]
    if not run:
        return None
    block = min(run, key=lambda j: body_bottom(ind, j))
    bottom = body_bottom(ind, block)
    extreme = min(ind.lows[j] for j in run)
    wick = bottom - extreme
    body = abs(ind.closes[block] - ind.opens[block])
    if wick < REJECTION_WICK_ATR * atr or wick < REJECTION_WICK_BODY_RATIO * body:
        return None
    return Zone('rejection', 'bullish', extreme, bottom, extreme, run[0], run[-1])


def reclaimed_block(ind: Indicators, i: int, direction: str, lookback: int = 90) -> Zone | None:
    """
    An order block from the other side of the curve, traded through and now overhead.

    Episode 5's definition, used verbatim: a bearish block is an **up** candle
    whose low is subsequently broken, a bullish one a **down** candle whose high
    is broken. It becomes *reclaimed* once price has traded through it on the
    opposite side of the market maker model — which here is a body close beyond
    it, not a wick.

    The two gates the source calls the gates — a higher-timeframe array, then
    displacement and a structure shift — are not in this function. They are
    conditions on the moment of entry, and they belong to the strategy.
    """
    if direction not in ('bullish', 'bearish'):
        raise ValueError(f'direction must be bullish or bearish, got {direction!r}')

    # Ten bars of separation, so "price traded through it and came back" has
    # somewhere to have happened.
    for j in range(i - 10, max(0, i - lookback) - 1, -1):
        if j < 0:
            break
        if direction == 'bearish':
            if not is_up(ind, j):
                continue
            if not any(ind.lows[k] < ind.lows[j] for k in range(j + 1, i + 1)):
                continue
            if not any(ind.closes[k] < body_bottom(ind, j) for k in range(j + 1, i + 1)):
                continue
            return Zone(
                'reclaimed', 'bearish', body_bottom(ind, j), body_top(ind, j),
                ind.highs[j], j, j,
            )

        if not is_down(ind, j):
            continue
        if not any(ind.highs[k] > ind.highs[j] for k in range(j + 1, i + 1)):
            continue
        if not any(ind.closes[k] > body_top(ind, j) for k in range(j + 1, i + 1)):
            continue
        return Zone(
            'reclaimed', 'bullish', body_bottom(ind, j), body_top(ind, j),
            ind.lows[j], j, j,
        )

    return None


def inversion_gap(ind: Indicators, i: int, lookback: int = 60) -> FairValueGap | None:
    """
    A fair value gap that failed and flipped roles — the newest one.

    Lectures 2 and 17: a bullish gap price closes below stops being support and
    becomes resistance. The returned gap keeps its original `kind`, so a `bisi`
    here is an *inverted* bisi and is therefore resistance, and a `sibi` is
    support. That reads backwards for exactly one second and is the point — the
    shape never changed, only the role did, which is what the source insists on.

    A gap price has since closed back through in its original direction is a
    reclaim, not an inversion, and is skipped.
    """
    start = max(2, i - lookback)

    for j in range(i, start - 1, -1):
        gap = fair_value_gap(ind, j)
        if gap is None:
            continue

        after = range(j + 1, i + 1)
        if gap.kind == 'bisi':
            failed_at = next((k for k in after if ind.closes[k] < gap.low), None)
            if failed_at is None:
                continue
            # Reclaimed rather than inverted: price closed back above it.
            if any(ind.closes[k] > gap.high for k in range(failed_at + 1, i + 1)):
                continue
            return gap

        failed_at = next((k for k in after if ind.closes[k] > gap.high), None)
        if failed_at is None:
            continue
        if any(ind.closes[k] < gap.low for k in range(failed_at + 1, i + 1)):
            continue
        return gap

    return None


def trendline(
    ind: Indicators, i: int, side: str, lookback: int = 60
) -> tuple[float, float] | None:
    """
    The diagonal a retail trader would have drawn, as (slope, intercept) in bar index.

    Lecture 20's phantom. Fitted by least squares through the confirmed pivots
    on one side, and rejected unless every one of them sits within
    TRENDLINE_TOLERANCE_ATR of the line — "perfectly or near perfectly" is the
    source's only standard, and without a tolerance any three points make a
    line.

    The value at bar `j` is `slope * j + intercept`. What matters about it is
    the orders resting along it, not the line.
    """
    atr = _atr_at(ind, i)
    if atr is None:
        return None

    pivots = _swing_lows(ind, i, lookback) if side == 'lows' else _swing_highs(ind, i, lookback)
    if len(pivots) < TRENDLINE_MIN_POINTS:
        return None

    points = sorted(pivots[:TRENDLINE_MIN_POINTS])
    n = len(points)
    mean_x = sum(p[0] for p in points) / n
    mean_y = sum(p[1] for p in points) / n

    sxx = sum((p[0] - mean_x) ** 2 for p in points)
    if sxx <= 0:
        return None

    slope = sum((p[0] - mean_x) * (p[1] - mean_y) for p in points) / sxx
    intercept = mean_y - slope * mean_x

    if max(abs(p[1] - (slope * p[0] + intercept)) for p in points) > TRENDLINE_TOLERANCE_ATR * atr:
        return None

    return (slope, intercept)
