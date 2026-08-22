"""
The dials: many small strategies, read on one bar, averaged into a needle.

This is the third thing in the package called a "strategy", and the distinction
matters as much as it does between `strategies.py` and `systems.py`:

    strategies.py   a document. Prose, given to the model, scored against what
                    the model tagged.

    systems.py      an executable trade. Returns a direction *and levels* — a
                    stop and a target — because `backtest.py` needs to know
                    where the trade dies.

    dials.py        an executable opinion. Returns a direction and nothing
                    else. No stop, no target, no position: a dial strategy is
                    only ever asked "long or short, right now", and the deck
                    averaged is the needle.

That difference is why this is a separate registry rather than a reuse of
`SYSTEMS`. A system that has not triggered on this bar is silent, and silence is
the normal case — a breakout system says nothing on 99% of bars. A dial that
says nothing 99% of the time is a broken dial. The two answer different
questions and a strategy written for one does not mean the same thing in the
other.

THREE LEVELS, AND WHY. Every strategy declares a `category` and a `group`, and
the page draws exactly three tiers from them:

    Summary          one needle, the mean of the category needles
      Category       Strategies · Indicators · News · Math · Other
        strategy     one needle each, toggleable

The category is the tier that carries meaning: those five are genuinely
different kinds of evidence, and a reader who does not trust one of them can
switch it off and watch the Summary move. The `group` below it is a label
rather than a level — "Momentum", "Liquidity" — so the leaf dials arrive
sorted into something legible instead of one flat wall of gauges.

Summary is the mean of the CATEGORY scores, not of every vote. Fifteen
indicators should not outvote seven structural reads purely by being more
numerous; each category is one kind of evidence and gets one voice. That is
also the arrangement TradingView uses between its oscillators and its moving
averages, and the reason its Summary needle sits between the two below it.

STRENGTH, NOT JUST DIRECTION. A vote carries an optional `strength` in 0..1
saying how hard it is being made. RSI at 71 and RSI at 96 are both "sell" and
they are not the same claim. Where a read can honestly quantify its conviction
it does, and the needle deflects by that much; where it cannot, the direction
alone stands and the strength is a full 1. Everything is still bounded by
±1 so no dial can shout down the rest of its category.

Every reading is allowed to abstain. `None` means the strategy looked and had
no opinion, and it is kept out of the average rather than counted as Neutral —
"no view" and "the view is neutral" are different readings, and averaging the
first into the second is how a dial ends up confident about a chart nobody
could read.

Adding another is a single entry:

    @_add('my-read', 'Indicators', 'Trend', '20 EMA against the 50.', warmup=60)
    def _my_read(ind: Indicators, i: int) -> Vote | None:
        fast, slow = ind.ema(20)[i], ind.ema(50)[i]
        if None in (fast, slow):
            return None
        return Vote('buy' if fast > slow else 'sell', 'the stack')

The News category is registered nowhere in this file, and that is deliberate:
news is not a function of the candle array. It is computed in `newsbias.js`
from the economic calendar and merged into the same deck by the Node server, so
the shape of a news dial and the shape of a chart dial are identical by the
time the page sees them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from . import patterns, quant
from .indicators import Indicators


#: The dial that is always present, however the categories come out. Named
#: rather than hardcoded in the page so both ends agree on the spelling.
SUMMARY = 'Summary'

#: The second tier, in the order the page draws them. News carries no Python
#: strategies — see the module docstring — but it is listed here so the page
#: can draw the dial and say it has nothing rather than omit it silently.
CATEGORIES = ('Strategies', 'Indicators', 'News', 'Math', 'Other')


@dataclass
class Vote:
    """One strategy's opinion of one bar: a direction, how hard, and why."""

    direction: str  # 'buy' | 'sell' | 'neutral'
    note: str = ''
    #: 0..1 conviction. None means "as hard as this read can be made", which
    #: is the right answer for a read that is genuinely binary.
    strength: float | None = None

    #: buy +1, sell -1, neutral 0 — the direction alone, for the counts.
    @property
    def score(self) -> int:
        return {'buy': 1, 'sell': -1}.get(self.direction, 0)

    @property
    def value(self) -> float:
        """
        What actually reaches the average: the direction, scaled by conviction.

        The magnitude is taken from `strength` and the SIGN is taken from
        `direction`, never the other way round. A read that returns a positive
        strength on a sell is a bug in that read, and resolving it in favour of
        the stated direction keeps the bug visible in the note instead of
        silently inverting a vote.
        """
        if self.strength is None:
            return float(self.score)
        return min(1.0, abs(self.strength)) * self.score


@dataclass
class Abstain:
    """
    A read that looked and had no opinion, and can say why.

    `None` has always been allowed and still is — it means the same thing. What
    this adds is the reason, and the reason turns out to matter more than it
    sounds: a deck full of dials saying "no opinion on this bar" is
    indistinguishable from a deck that is broken. "the feed carries no volume"
    and "no sweep in the last 30 bars" are the difference between a reader
    trusting the instrument and a reader assuming it is faulty.

    It is not a vote. It never reaches an average.
    """

    reason: str = 'no opinion on this bar'


@dataclass
class DialStrategy:
    name: str
    #: The label under the category — a heading for the leaf dials, not a
    #: level of averaging. Any string.
    group: str
    description: str
    #: Bars of history before the reading means anything. Below this the
    #: strategy abstains rather than voting off a half-warm indicator.
    warmup: int
    read: Callable[[Indicators, int], Vote | None]
    #: Which of CATEGORIES this feeds. Defaults to 'Other' so a strategy
    #: written without one still lands somewhere real.
    category: str = 'Other'

    def to_dict(self) -> dict:
        return {
            'name': self.name,
            'category': self.category,
            'group': self.group,
            'description': self.description,
            'warmup': self.warmup,
        }


# ---------------------------------------------------------------------------
# The registry
# ---------------------------------------------------------------------------

DIAL_STRATEGIES: dict[str, DialStrategy] = {}


def register(strategy: DialStrategy) -> DialStrategy:
    """Add a strategy to the registry, refusing to silently replace one."""
    if strategy.name in DIAL_STRATEGIES:
        raise KeyError(f'a dial strategy called "{strategy.name}" is already registered')
    if strategy.category not in CATEGORIES:
        raise ValueError(
            f'{strategy.name} is in category "{strategy.category}", which is not one of '
            f'{", ".join(CATEGORIES)}'
        )
    DIAL_STRATEGIES[strategy.name] = strategy
    return strategy


def _add(name: str, category: str, group: str, description: str, warmup: int):
    """Decorator form, so a read and its registration stay in one place."""

    def wrap(read):
        register(
            DialStrategy(
                name=name,
                group=group,
                description=description,
                warmup=warmup,
                read=read,
                category=category,
            )
        )
        return read

    return wrap


def _cap(value: float, scale: float) -> float:
    """
    `value` measured against `scale`, clamped into 0..1.

    Every strength in this file is one of these: a distance in ATR, an
    oscillator's travel past its own band, a t-statistic. The scale is the
    point at which a read is as convinced as it is ever going to get, and it is
    stated at each call site rather than hidden in a constant, because the
    right scale for "ATR of separation" has nothing to do with the right scale
    for "standard deviations of drift".
    """
    if scale <= 0:
        return 0.0
    return min(1.0, abs(value) / scale)


def _atr(ind: Indicators, i: int, period: int = 14) -> float | None:
    value = ind.atr(period)[i]
    return value if value else None


def _recent(ind: Indicators, i: int, lookback: int, detect):
    """
    The most recent bar within `lookback` where `detect` found something.

    Returns `(bars_ago, what_it_found)`, or None.

    THIS IS THE FIX FOR THE WHOLE CATEGORY. A sweep, a displacement, an
    immediate rebalance and a volume imbalance are *events*: on a real chart
    they happen on a handful of bars out of two hundred. Asked only about the
    bar in front of it, a dial built on one of them abstains on 95% of bars —
    which is precisely the "a dial that says nothing 99% of the time is broken"
    failure this module's own docstring warns about, and it is what the deck
    was actually doing.

    A dial is not asked "did this just happen". It is asked "what does this
    read say about the market right now", and the honest answer to that after a
    sweep four bars ago is still the sweep. So the detector is walked backwards
    and the caller fades the strength by how old the event is — an event that
    has aged out of the window stops being a reading rather than quietly
    becoming a weaker one.

    Causality is unaffected: every call reads bars 0..j for j <= i.
    """
    for j in range(i, max(-1, i - lookback), -1):
        found = detect(j)
        if found is not None:
            return i - j, found
    return None


def _faded(age: int, lookback: int, floor: float = 0.25) -> float:
    """
    How much of a reading survives `age` bars.

    Linear rather than exponential, and floored rather than decayed to nothing:
    an order block twenty bars back is a weaker claim than one made on this bar
    and it is not *no* claim, because the level is still on the chart.
    """
    return max(floor, 1 - age / max(1, lookback))


# ===========================================================================
# INDICATORS — the classic instruments, read the way a chart package reads them
# ===========================================================================

# -- Trend ------------------------------------------------------------------


@_add('ema-stack', 'Indicators', 'Trend', '20 EMA against the 50.', 60)
def _ema_stack(ind: Indicators, i: int) -> Vote | None:
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    atr = _atr(ind, i)
    if fast is None or slow is None or atr is None:
        return None
    if fast == slow:
        return Vote('neutral', 'stacked flat')
    up = fast > slow
    return Vote(
        'buy' if up else 'sell',
        f'20 EMA {"over" if up else "under"} the 50 by {abs(fast - slow) / atr:.2f} ATR',
        _cap(fast - slow, 1.5 * atr),
    )


@_add('ema-200', 'Indicators', 'Trend', 'Price against the 200 EMA.', 210)
def _ema_200(ind: Indicators, i: int) -> Vote | None:
    slow = ind.ema(200)[i]
    atr = _atr(ind, i)
    if slow is None or atr is None:
        return None
    close = ind.closes[i]
    return Vote(
        'buy' if close > slow else 'sell',
        f'price {"above" if close > slow else "below"} the 200 EMA by {abs(close - slow) / atr:.1f} ATR',
        _cap(close - slow, 3 * atr),
    )


@_add('sma-cross', 'Indicators', 'Trend', 'The 50 SMA against the 200 — the long cross.', 210)
def _sma_cross(ind: Indicators, i: int) -> Vote | None:
    fast, slow = ind.sma(50)[i], ind.sma(200)[i]
    atr = _atr(ind, i)
    if fast is None or slow is None or atr is None:
        return None
    if fast == slow:
        return Vote('neutral', 'the averages are crossing')
    up = fast > slow
    return Vote(
        'buy' if up else 'sell',
        f'50 SMA {"above" if up else "below"} the 200 — {"golden" if up else "death"} cross',
        _cap(fast - slow, 3 * atr),
    )


@_add('adx-direction', 'Indicators', 'Trend',
      'Directional movement, but only when ADX says there is a trend.', 40)
def _adx_direction(ind: Indicators, i: int) -> Vote | None:
    adx, pdi, mdi = (series[i] for series in ind.adx(14))
    if None in (adx, pdi, mdi):
        return None
    # Below 20 this is a range and DMI is describing noise. Abstaining is
    # honest; voting neutral would drag a real trend read toward the middle.
    if adx < 20:
        return None
    return Vote(
        'buy' if pdi > mdi else 'sell',
        f'ADX {adx:.0f}, {"+DI" if pdi > mdi else "-DI"} leading',
        # 20 is the floor for a trend existing at all and 45 is a strong one;
        # the spread between the DI lines says how one-sided it is.
        # Half how much of a trend there is, half how one-sided it is.
        _cap(adx - 20, 25) * 0.5 + _cap(pdi - mdi, 30) * 0.5,
    )


@_add('supertrend', 'Indicators', 'Trend', 'The ATR trailing stop, and which side of it price is on.', 40)
def _supertrend(ind: Indicators, i: int) -> Vote | None:
    trend, line = ind.supertrend(10, 3.0)
    atr = _atr(ind, i)
    if trend[i] is None or line[i] is None or atr is None:
        return None
    up = trend[i] > 0
    return Vote(
        'buy' if up else 'sell',
        f'supertrend {"long" if up else "short"}, stop at {line[i]:.2f}',
        _cap(ind.closes[i] - line[i], 3 * atr),
    )


# -- Momentum ---------------------------------------------------------------


@_add('macd', 'Indicators', 'Momentum', 'MACD(12,26,9) — the line against its signal.', 60)
def _macd(ind: Indicators, i: int) -> Vote | None:
    line, signal, hist = (series[i] for series in ind.macd())
    atr = _atr(ind, i)
    if None in (line, signal, hist) or atr is None:
        return None
    if hist == 0:
        return Vote('neutral', 'line sitting on its signal')
    up = hist > 0
    return Vote(
        'buy' if up else 'sell',
        f'histogram {hist:+.4f}, line {"above" if up else "below"} signal',
        _cap(hist, 0.5 * atr),
    )


@_add('rsi', 'Indicators', 'Momentum', 'RSI(14) against its midline and its bands.', 30)
def _rsi(ind: Indicators, i: int) -> Vote | None:
    value = ind.rsi(14)[i]
    if value is None:
        return None
    if value >= 70:
        return Vote('sell', f'RSI {value:.0f} — overbought', 0.6 + _cap(value - 70, 30) * 0.4)
    if value <= 30:
        return Vote('buy', f'RSI {value:.0f} — oversold', 0.6 + _cap(30 - value, 30) * 0.4)
    if 45 <= value <= 55:
        return Vote('neutral', f'RSI {value:.0f}')
    return Vote('buy' if value > 55 else 'sell', f'RSI {value:.0f}', _cap(value - 50, 25))


@_add('stochastic', 'Indicators', 'Momentum',
      'Stochastic(14,3) — an extreme, and %K turning out of it.', 30)
def _stochastic(ind: Indicators, i: int) -> Vote | None:
    k_series, d_series = ind.stochastic()
    k, d = k_series[i], d_series[i]
    if k is None or d is None:
        return None
    # The reading a chart package gives: oversold is only a buy once %K has
    # actually turned up through %D. An extreme on its own is a market that is
    # still falling, and half of them keep falling.
    if k < 20 and k > d:
        return Vote('buy', f'%K {k:.0f} turning up out of oversold', 0.6 + _cap(20 - k, 20) * 0.4)
    if k > 80 and k < d:
        return Vote('sell', f'%K {k:.0f} turning down out of overbought', 0.6 + _cap(k - 80, 20) * 0.4)
    return Vote('neutral', f'%K {k:.0f}, %D {d:.0f}')


@_add('cci', 'Indicators', 'Momentum', 'CCI(20) beyond ±100 — price stretched from its own mean.', 30)
def _cci(ind: Indicators, i: int) -> Vote | None:
    value = ind.cci(20)[i]
    if value is None:
        return None
    if value >= 100:
        return Vote('sell', f'CCI {value:.0f} — stretched high', 0.5 + _cap(value - 100, 200) * 0.5)
    if value <= -100:
        return Vote('buy', f'CCI {value:.0f} — stretched low', 0.5 + _cap(-100 - value, 200) * 0.5)
    return Vote('neutral', f'CCI {value:.0f} — inside the bands')


@_add('williams-r', 'Indicators', 'Momentum', 'Williams %R(14) — where the close sits in the recent range.', 25)
def _williams_r(ind: Indicators, i: int) -> Vote | None:
    value = ind.williams_r(14)[i]
    if value is None:
        return None
    if value >= -20:
        return Vote('sell', f'%R {value:.0f} — at the top of the range', 0.5 + _cap(value + 20, 20) * 0.5)
    if value <= -80:
        return Vote('buy', f'%R {value:.0f} — at the bottom of the range', 0.5 + _cap(-80 - value, 20) * 0.5)
    return Vote('neutral', f'%R {value:.0f}')


@_add('momentum-20', 'Indicators', 'Momentum', 'Close against where it was 20 bars ago.', 25)
def _momentum_20(ind: Indicators, i: int) -> Vote | None:
    change = ind.roc(20)[i]
    atr = _atr(ind, i)
    if change is None or atr is None:
        return None
    moved = ind.closes[i] - ind.closes[i - 20]
    # A move smaller than a tenth of one bar's range over twenty bars is a
    # flat market, whatever sign the arithmetic came out with.
    if abs(moved) < 0.1 * atr:
        return Vote('neutral', 'flat over 20 bars')
    return Vote('buy' if moved > 0 else 'sell', f'{change:+.2%} over 20 bars', _cap(moved, 4 * atr))


# -- Volatility -------------------------------------------------------------


@_add('bollinger-position', 'Indicators', 'Volatility',
      'Where price sits inside its own 20-bar volatility envelope.', 30)
def _bollinger_position(ind: Indicators, i: int) -> Vote | None:
    upper, mid, lower = (series[i] for series in ind.bollinger())
    if None in (upper, mid, lower) or upper == lower:
        return None
    # %B: 0 at the lower band, 1 at the upper, 0.5 at the mean.
    position = (ind.closes[i] - lower) / (upper - lower)
    if 0.45 <= position <= 0.55:
        return Vote('neutral', f'%B {position:.2f} — on the mean')
    return Vote(
        'buy' if position > 0.5 else 'sell',
        f'%B {position:.2f} — {"upper" if position > 0.5 else "lower"} half of the envelope',
        _cap(position - 0.5, 0.5),
    )


@_add('keltner-break', 'Indicators', 'Volatility',
      'A close outside the Keltner channel — volatility expanding with a direction.', 40)
def _keltner_break(ind: Indicators, i: int) -> Vote | None:
    upper, _, lower = (series[i] for series in ind.keltner(20, 1.5))
    atr = _atr(ind, i)
    if upper is None or lower is None or atr is None:
        return None
    close = ind.closes[i]
    if close > upper:
        return Vote('buy', f'closed {(close - upper) / atr:.2f} ATR above the channel',
                    0.5 + _cap(close - upper, 2 * atr) * 0.5)
    if close < lower:
        return Vote('sell', f'closed {(lower - close) / atr:.2f} ATR below the channel',
                    0.5 + _cap(lower - close, 2 * atr) * 0.5)
    return Vote('neutral', 'inside the channel')


# -- Volume -----------------------------------------------------------------


@_add('mfi', 'Indicators', 'Volume', 'Money Flow Index(14) — RSI weighted by volume.', 30)
def _mfi(ind: Indicators, i: int) -> Vote | Abstain | None:
    # Abstains rather than voting on a feed with no volume — spot forex and
    # several other sources ship none, and an MFI of 50 built from zeros is a
    # reading nobody took.
    if not ind.has_volume():
        return Abstain('this feed carries no volume')

    value = ind.mfi(14)[i]
    if value is None:
        return Abstain('not enough history for a money flow reading')
    if value >= 80:
        return Vote('sell', f'MFI {value:.0f} — money flow overbought', 0.6 + _cap(value - 80, 20) * 0.4)
    if value <= 20:
        return Vote('buy', f'MFI {value:.0f} — money flow oversold', 0.6 + _cap(20 - value, 20) * 0.4)
    if 45 <= value <= 55:
        return Vote('neutral', f'MFI {value:.0f}')
    return Vote('buy' if value > 55 else 'sell', f'MFI {value:.0f}', _cap(value - 50, 30))


@_add('obv-trend', 'Indicators', 'Volume', 'On-balance volume against its own 20-bar mean.', 40)
def _obv_trend(ind: Indicators, i: int) -> Vote | Abstain | None:
    if not ind.has_volume():
        return Abstain('this feed carries no volume')

    series = ind.obv()
    if series[i] is None or i < 20:
        return Abstain('not enough history for a 20-bar mean')

    window = [v for v in series[i - 19 : i + 1] if v is not None]
    if len(window) < 20:
        return Abstain('not enough history for a 20-bar mean')

    mean = sum(window) / len(window)
    spread = max(window) - min(window)
    if spread <= 0:
        return Vote('neutral', 'no volume flow either way')

    above = series[i] > mean
    return Vote(
        'buy' if above else 'sell',
        f'OBV {"above" if above else "below"} its 20-bar mean',
        _cap(series[i] - mean, spread / 2),
    )


# ===========================================================================
# STRATEGIES — the vault's price-action reads, each cut down to a direction
# ===========================================================================

# -- Structure --------------------------------------------------------------


#: How far back a break of structure still describes the market. Structure is
#: the slowest of the price-action reads, so this is the longest window here.
STRUCTURE_LOOKBACK = 30


@_add('market-structure', 'Strategies', 'Structure',
      'The last break of structure, and whether it went with the trend.', 90)
def _market_structure(ind: Indicators, i: int) -> Vote | Abstain | None:
    # A break is an event, and a dial is asked every bar — so walk back to the
    # most recent one and report the state it left behind, fading it as it ages.
    found = _recent(ind, i, STRUCTURE_LOOKBACK, lambda j: patterns.structure_shift(ind, j))
    if found is None:
        return Abstain(f'structure has not broken either way in the last {STRUCTURE_LOOKBACK} bars')

    age, shift = found
    bullish = shift.startswith('bullish')
    return Vote(
        'buy' if bullish else 'sell',
        f'last break was a {shift.replace("-", " ")}' + (f', {age} bars ago' if age else ''),
        _faded(age, STRUCTURE_LOOKBACK, floor=0.3),
    )


@_add('range-position', 'Strategies', 'Structure',
      'Where price sits between the recent swing high and low.', 60)
def _range_position(ind: Indicators, i: int) -> Vote | Abstain | None:
    high, low = ind.swing_high(i, span=3), ind.swing_low(i, span=3)
    if high is None or low is None or high <= low:
        return Abstain('no confirmed swing high and low yet to measure a range between')
    position = (ind.closes[i] - low) / (high - low)
    if position > 0.66:
        return Vote('sell', f'{position:.0%} of the range — premium', 0.4 + _cap(position - 0.66, 0.34) * 0.6)
    if position < 0.34:
        return Vote('buy', f'{position:.0%} of the range — discount', 0.4 + _cap(0.34 - position, 0.34) * 0.6)
    return Vote('neutral', f'{position:.0%} of the range — equilibrium')


@_add('swing-trend', 'Strategies', 'Structure',
      'The last two swing highs and the last two lows — higher, or lower.', 90)
def _swing_trend(ind: Indicators, i: int) -> Vote | Abstain | None:
    highs = patterns.swing_highs(ind, i, lookback=60)
    lows = patterns.swing_lows(ind, i, lookback=60)
    if len(highs) < 2 or len(lows) < 2:
        return Abstain('fewer than two confirmed swings on each side to compare')

    # Newest first, so [0] is the later pivot of each pair.
    higher_high = highs[0][1] > highs[1][1]
    higher_low = lows[0][1] > lows[1][1]

    if higher_high and higher_low:
        return Vote('buy', 'higher high and higher low', 0.9)
    if not higher_high and not higher_low:
        return Vote('sell', 'lower high and lower low', 0.9)
    # One of each is the shape of a range, or of a trend about to turn. Both
    # readings are honest as Neutral and neither is a direction.
    return Vote('neutral', 'highs and lows disagree — a range')


# -- Liquidity --------------------------------------------------------------


#: How far back a liquidity event is still describing the market. A pool run
#: thirty bars ago is why price is where it is; a hundred bars ago it is
#: history. Ours, like everything else in this file that is a number.
SWEEP_LOOKBACK = 30


@_add('sweep', 'Strategies', 'Liquidity', 'The last pool taken and rejected, and which way it points.', 90)
def _sweep(ind: Indicators, i: int) -> Vote | Abstain | None:
    found = _recent(ind, i, SWEEP_LOOKBACK, lambda j: patterns.sweep(ind, j))
    if found is None:
        return Abstain(f'no pool swept in the last {SWEEP_LOOKBACK} bars')

    age, swept = found
    # A high taken and rejected points down, and the reverse. The direction is
    # away from the side that was run.
    down = swept.side == 'buy'
    return Vote(
        'sell' if down else 'buy',
        f'{"buy" if down else "sell"} side swept at {swept.level:.5g}, '
        f'{swept.depth_atr:.1f} ATR deep' + (f', {age} bars ago' if age else ''),
        (0.5 + _cap(swept.depth_atr, 2.0) * 0.5) * _faded(age, SWEEP_LOOKBACK),
    )


@_add('equal-pools', 'Strategies', 'Liquidity',
      'Which pool of relative equals is nearer — that is the draw.', 90)
def _equal_pools(ind: Indicators, i: int) -> Vote | Abstain | None:
    highs = patterns.relative_equal_highs(ind, i)
    lows = patterns.relative_equal_lows(ind, i)
    close = ind.closes[i]

    if highs is None and lows is None:
        return Abstain('no pool of relative equals on either side')
    if highs is None:
        return Vote('sell', f'only a sell-side pool, at {lows:.5g}', 0.6)
    if lows is None:
        return Vote('buy', f'only a buy-side pool, at {highs:.5g}', 0.6)

    # Price is drawn to liquidity, so the nearer pool is the likelier draw.
    up, down = abs(highs - close), abs(close - lows)
    if up == down:
        return Vote('neutral', 'pools equidistant')
    total = up + down
    return Vote(
        'buy' if up < down else 'sell',
        f'nearer pool is the {"buy" if up < down else "sell"} side',
        abs(down - up) / total if total else 0.0,
    )


# -- Imbalance --------------------------------------------------------------


@_add('open-gaps', 'Strategies', 'Imbalance', 'Unfilled fair value gaps above versus below.', 90)
def _open_gaps(ind: Indicators, i: int) -> Vote | Abstain | None:
    close = ind.closes[i]
    gaps = patterns.open_gaps(ind, i, lookback=60)
    if not gaps:
        return Abstain('no unfilled gaps in the last 60 bars')

    above = sum(1 for g in gaps if g.low > close)
    below = sum(1 for g in gaps if g.high < close)
    if above == below:
        return Vote('neutral', f'{above} above, {below} below')
    # An unfilled gap is unfinished business and price tends toward it.
    return Vote(
        'buy' if above > below else 'sell',
        f'{above} gap(s) above, {below} below',
        _cap(above - below, 3),
    )


@_add('fvg-reaction', 'Strategies', 'Imbalance',
      'Price trading inside an unfilled gap, and which way that gap faces.', 90)
def _fvg_reaction(ind: Indicators, i: int) -> Vote | Abstain | None:
    close = ind.closes[i]
    gaps = patterns.open_gaps(ind, i, lookback=60)
    inside = [g for g in gaps if g.contains(close)]
    if not inside:
        return Abstain(
            f'price is not inside any of the {len(gaps)} unfilled gap(s) on the chart'
            if gaps
            else 'no unfilled gaps in the last 60 bars'
        )

    bullish = sum(1 for g in inside if g.kind == 'bisi')
    bearish = len(inside) - bullish
    if bullish == bearish:
        return Vote('neutral', 'inside gaps facing both ways')

    # A BISI is where buyers left the market unfilled behind them; price
    # sitting in one is sitting on the side that has to be defended.
    up = bullish > bearish
    return Vote(
        'buy' if up else 'sell',
        f'inside {"a BISI — buy-side" if up else "a SIBI — sell-side"} imbalance',
        0.7,
    )


#: Bars an imbalance is still the most recent thing that happened to price.
#: Shorter than the liquidity window: an unfilled gap is a level and stays one,
#: but "the last candle rebalanced" stops being news quickly.
IMBALANCE_LOOKBACK = 12


@_add('rebalance', 'Strategies', 'Imbalance',
      'The last oversized candle that was immediately rebalanced — a continuation tell.', 40)
def _rebalance(ind: Indicators, i: int) -> Vote | Abstain | None:
    found = _recent(ind, i, IMBALANCE_LOOKBACK, lambda j: patterns.immediate_rebalance(ind, j))
    if found is None:
        return Abstain(f'no immediate rebalance in the last {IMBALANCE_LOOKBACK} bars')

    age, signal = found
    return Vote(
        'sell' if signal == 'bearish' else 'buy',
        f'{signal} immediate rebalance' + (f', {age} bars ago' if age else ''),
        0.7 * _faded(age, IMBALANCE_LOOKBACK),
    )


@_add('volume-imbalance', 'Strategies', 'Imbalance',
      'The last two adjacent candles whose bodies did not touch.', 20)
def _volume_imbalance(ind: Indicators, i: int) -> Vote | Abstain | None:
    atr = _atr(ind, i)
    if atr is None:
        return Abstain('not enough history for an ATR to measure it against')

    found = _recent(ind, i, IMBALANCE_LOOKBACK, lambda j: patterns.volume_imbalance(ind, j))
    if found is None:
        return Abstain(f'no volume imbalance in the last {IMBALANCE_LOOKBACK} bars')

    age, (low, high) = found
    # The gap opens in the direction price is being delivered — read at the bar
    # that opened it, not at wherever price has since wandered to.
    up = ind.closes[i - age] >= high
    return Vote(
        'buy' if up else 'sell',
        f'volume imbalance {low:.5g}-{high:.5g}' + (f', {age} bars ago' if age else ''),
        (0.3 + _cap(high - low, atr) * 0.7) * _faded(age, IMBALANCE_LOOKBACK),
    )


@_add('displacement', 'Strategies', 'Imbalance',
      'The last decisive 1-3 candle move, and which way it went.', 40)
def _displacement(ind: Indicators, i: int) -> Vote | Abstain | None:
    found = _recent(ind, i, IMBALANCE_LOOKBACK, lambda j: patterns.displacement(ind, j))
    if found is None:
        return Abstain(f'nothing displaced in the last {IMBALANCE_LOOKBACK} bars')

    age, move = found
    return Vote(
        'buy' if move.direction == 'up' else 'sell',
        f'{move.size_atr:.1f} ATR displacement {move.direction}'
        + (f', {age} bars ago' if age else ''),
        _cap(move.size_atr, 3.0) * _faded(age, IMBALANCE_LOOKBACK, floor=0.35),
    )


# -- Order blocks -----------------------------------------------------------


#: How far back a block is still a level worth reacting to. Blocks are levels
#: rather than events, so this is longer than the imbalance window.
BLOCK_LOOKBACK = 20


def _block(ind: Indicators, i: int, direction: str):
    """
    The most recent order block of `direction` at or before bar `i`.

    `patterns.order_block` asks "is there a block behind the move ending at
    exactly this bar", which is the right question for a system deciding
    whether to enter now and the wrong one for a dial. A block found six bars
    ago is still drawn on the chart, and price is still going to react to it.
    """
    found = _recent(ind, i, BLOCK_LOOKBACK, lambda j: patterns.order_block(ind, j, direction))
    return found[1] if found else None


@_add('order-block', 'Strategies', 'Order blocks',
      'The nearer validated order block, and which way it faces.', 90)
def _order_block(ind: Indicators, i: int) -> Vote | Abstain | None:
    close = ind.closes[i]
    bullish = _block(ind, i, 'bullish')
    bearish = _block(ind, i, 'bearish')

    if bullish is None and bearish is None:
        return Abstain(f'no validated order block in the last {BLOCK_LOOKBACK} bars')
    if bearish is None:
        return Vote('buy', f'bullish block at {bullish.anchor:.5g}', 0.6)
    if bullish is None:
        return Vote('sell', f'bearish block at {bearish.anchor:.5g}', 0.6)

    up, down = abs(close - bullish.anchor), abs(close - bearish.anchor)
    if up == down:
        return Vote('neutral', 'blocks equidistant')
    total = up + down
    return Vote(
        'buy' if up < down else 'sell',
        f'nearer block is {"bullish" if up < down else "bearish"}',
        abs(down - up) / total if total else 0.0,
    )


@_add('breaker', 'Strategies', 'Order blocks',
      'An order block price closed through — the level with its polarity flipped.', 90)
def _breaker(ind: Indicators, i: int) -> Vote | None:
    """
    A block that failed is not a dead level, it is the opposite level.

    Demand that price closed underneath is where the trapped buyers are, and
    they sell their loss back into the retest — which is why a broken bullish
    block reads bearish rather than reading as nothing. The test is a CLOSE
    beyond the block, matching `order_block_validated`: a wick through is price
    visiting, a close beyond is the level failing.
    """
    close = ind.closes[i]

    bullish = _block(ind, i, 'bullish')
    if bullish is not None:
        broken = any(ind.closes[j] < bullish.low for j in range(bullish.end + 1, i + 1))
        if broken and close <= bullish.high:
            return Vote('sell', f'bullish block at {bullish.low:.5g} broken — now supply', 0.7)

    bearish = _block(ind, i, 'bearish')
    if bearish is not None:
        broken = any(ind.closes[j] > bearish.high for j in range(bearish.end + 1, i + 1))
        if broken and close >= bearish.low:
            return Vote('buy', f'bearish block at {bearish.high:.5g} broken — now demand', 0.7)

    if bullish is None and bearish is None:
        return Abstain(f'no order block in the last {BLOCK_LOOKBACK} bars to break')
    return Abstain('no block has been broken — they are still holding')


# -- Value ------------------------------------------------------------------


@_add('vwap-condition', 'Strategies', 'Value',
      'The value-area condition: discovery, balance, or unclear.', 150)
def _vwap_condition(ind: Indicators, i: int) -> Vote | Abstain | None:
    if not ind.has_volume():
        return Abstain('this feed carries no volume, so there is no value area to read')

    state = patterns.condition(ind, i)
    if state == 'discovery_up':
        return Vote('buy', 'acceptance above value — discovery up', 0.9)
    if state == 'discovery_down':
        return Vote('sell', 'acceptance below value — discovery down', 0.9)
    if state == 'balanced':
        return Vote('neutral', 'rotating inside value — balanced')
    # no_clear_condition is a real answer and the most common one. It is an
    # abstention rather than a neutral vote, for the reason in the docstring.
    return Abstain('no clear condition — neither accepted outside value nor rotating inside it')


@_add('vwap-side', 'Strategies', 'Value', 'Price against rolling VWAP.', 150)
def _vwap_side(ind: Indicators, i: int) -> Vote | Abstain | None:
    if not ind.has_volume():
        return Abstain('this feed carries no volume, and a VWAP without volume is a moving average')

    bands = patterns.vwap_bands(ind, i)
    atr = _atr(ind, i)
    if bands is None or atr is None:
        return Abstain('not enough history to anchor a VWAP')
    _, vwap, _ = bands
    close = ind.closes[i]
    if close == vwap:
        return Vote('neutral', 'at VWAP')
    return Vote(
        'buy' if close > vwap else 'sell',
        f'{"above" if close > vwap else "below"} VWAP {vwap:.2f}',
        _cap(close - vwap, 2 * atr),
    )


@_add('vwap-rejection', 'Strategies', 'Value',
      'A value-area band probed and refused in the last few bars.', 150)
def _vwap_rejection(ind: Indicators, i: int) -> Vote | Abstain | None:
    if not ind.has_volume():
        return Abstain('this feed carries no volume, so there are no value-area bands to reject')

    found = _recent(ind, i, IMBALANCE_LOOKBACK, lambda j: patterns.rejection(ind, j))
    if found is None:
        return Abstain(f'neither band probed and refused in the last {IMBALANCE_LOOKBACK} bars')

    age, band = found
    # The upper band refused is a rejection of higher prices.
    return Vote(
        'sell' if band == 'upper' else 'buy',
        f'{band} band rejected' + (f', {age} bars ago' if age else ''),
        0.8 * _faded(age, IMBALANCE_LOOKBACK, floor=0.4),
    )


# -- Setups -----------------------------------------------------------------


@_add('channel-break', 'Strategies', 'Setups',
      'A close beyond the 20-bar channel as it stood before this bar.', 40)
def _channel_break(ind: Indicators, i: int) -> Vote | None:
    if i < 1:
        return None
    high_ch, low_ch = ind.donchian(20)
    prev_high, prev_low = high_ch[i - 1], low_ch[i - 1]
    atr = _atr(ind, i)
    if prev_high is None or prev_low is None or atr is None:
        return None

    close = ind.closes[i]
    if close > prev_high:
        return Vote('buy', f'closed above the 20-bar high at {prev_high:.2f}',
                    0.5 + _cap(close - prev_high, 2 * atr) * 0.5)
    if close < prev_low:
        return Vote('sell', f'closed below the 20-bar low at {prev_low:.2f}',
                    0.5 + _cap(prev_low - close, 2 * atr) * 0.5)
    return Vote('neutral', 'inside the 20-bar channel')


@_add('pullback-state', 'Strategies', 'Setups',
      'A trend with price back at its 20 EMA — the pullback, not the trend.', 60)
def _pullback_state(ind: Indicators, i: int) -> Vote | Abstain | None:
    """
    Deliberately silent unless price is actually AT the mean.

    `ema-stack` already reports the trend on every bar. What this adds is the
    one condition the trend read cannot see: that price has come back to the
    average and is being offered at a discount to it. Voting with the trend on
    every bar would make this a second, louder copy of `ema-stack`.
    """
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    atr = _atr(ind, i)
    if fast is None or slow is None or atr is None:
        return None

    close, low, high = ind.closes[i], ind.lows[i], ind.highs[i]
    distance = abs(close - fast)
    if distance > 0.5 * atr:
        return Abstain(f'price is {distance / atr:.1f} ATR from the 20 EMA — not a pullback')

    if fast > slow and low <= fast:
        return Vote('buy', 'pullback into the 20 EMA in an uptrend', 0.8 - _cap(distance, atr) * 0.3)
    if fast < slow and high >= fast:
        return Vote('sell', 'pullback into the 20 EMA in a downtrend', 0.8 - _cap(distance, atr) * 0.3)
    return Abstain('at the 20 EMA, but the bar never traded through it')


# ===========================================================================
# MATH — statistics on the returns, each with a measure of whether it means
#        anything
# ===========================================================================


@_add('ar1-regime', 'Math', 'Regime',
      'AR(1) on log returns: momentum, mean reverting, or neither.', 150)
def _ar1_regime(ind: Indicators, i: int) -> Vote | Abstain | None:
    """
    The regime read decides which *family* of setup applies, so it votes with
    the trend under momentum and against it under mean reversion.

    A neutral label is an abstention. The whole point of the deadband and the
    R-squared floor is that a signed coefficient explaining nothing is noise
    wearing a regime name, and it should not reach the needle at all.
    """
    label = patterns.ar1_label(ind, i)
    if label == 'neutral':
        return Abstain('no regime — the coefficient is inside the deadband, or it explains nothing')

    fitted = patterns.ar1(ind, i)
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    if fitted is None or fast is None or slow is None:
        return Abstain('not enough returns to fit AR(1)')

    w, _ = fitted
    trending_up = fast > slow
    strength = _cap(w, 0.15)

    if label == 'momentum':
        return Vote('buy' if trending_up else 'sell', f'momentum regime (w {w:+.3f}) — with the trend', strength)
    return Vote('sell' if trending_up else 'buy', f'mean-reverting regime (w {w:+.3f}) — against the trend', strength)


@_add('regression-slope', 'Math', 'Regression',
      'Least squares slope of the last 60 closes, kept only when the fit explains something.', 90)
def _regression_slope(ind: Indicators, i: int) -> Vote | Abstain | None:
    fitted = quant.regression(ind, i, window=60)
    atr = _atr(ind, i)
    if fitted is None or atr is None:
        return Abstain('not enough closes to fit a line to')

    slope, r2 = fitted
    # A slope with no R² is a number that always exists and always has a sign.
    if r2 < quant.MIN_R2:
        return Abstain(f'R² {r2:.2f} — the line explains too little for its sign to mean anything')

    travel = slope * 60
    return Vote(
        'buy' if slope > 0 else 'sell',
        f'{travel / atr:+.1f} ATR over 60 bars, R² {r2:.2f}',
        _cap(travel, 6 * atr) * min(1.0, r2 / 0.5),
    )


@_add('z-score', 'Math', 'Dispersion',
      'How far the close is from its own 20-bar mean, in standard deviations.', 40)
def _z_score(ind: Indicators, i: int) -> Vote | None:
    z = quant.zscore(ind, i, window=20)
    if z is None:
        return None
    if abs(z) < 0.5:
        return Vote('neutral', f'z {z:+.2f} — at the mean')
    # A stretched price is a mean-reversion read: the vote is against the
    # deviation, not with it.
    return Vote('sell' if z > 0 else 'buy', f'z {z:+.2f} from the 20-bar mean', _cap(z, 2.5))


@_add('hurst', 'Math', 'Regime',
      'The Hurst exponent: does this series persist, or does it revert?', 160)
def _hurst(ind: Indicators, i: int) -> Vote | Abstain | None:
    h = quant.hurst(ind, i, window=128)
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    if h is None or fast is None or slow is None:
        return Abstain('not enough returns to estimate an exponent')

    # R/S is biased on short samples; anything this close to a coin flip is no
    # reading at all rather than a weak one.
    if abs(h - quant.HURST_NEUTRAL) < quant.HURST_DEADBAND:
        return Abstain(f'H {h:.2f} — inside the deadband, indistinguishable from a random walk')

    trending_up = fast > slow
    strength = _cap(h - quant.HURST_NEUTRAL, 0.3)

    if h > quant.HURST_NEUTRAL:
        return Vote('buy' if trending_up else 'sell', f'H {h:.2f} — persistent, with the trend', strength)
    return Vote('sell' if trending_up else 'buy', f'H {h:.2f} — reverting, against the trend', strength)


@_add('efficiency-ratio', 'Math', 'Regression',
      "Kaufman's efficiency ratio — how much of the travel went somewhere.", 40)
def _efficiency_ratio(ind: Indicators, i: int) -> Vote | None:
    er = quant.efficiency_ratio(ind, i, window=20)
    if er is None:
        return None
    if abs(er) < 0.1:
        return Vote('neutral', f'ER {er:+.2f} — all travel, no progress')
    return Vote('buy' if er > 0 else 'sell', f'ER {er:+.2f} over 20 bars', _cap(er, 0.5))


@_add('drift-t', 'Math', 'Dispersion',
      'The t-statistic of the mean return: is the drift bigger than the noise?', 90)
def _drift_t(ind: Indicators, i: int) -> Vote | None:
    t = quant.drift_t(ind, i, window=60)
    if t is None:
        return None
    if abs(t) < 1:
        return Vote('neutral', f't {t:+.2f} — drift is inside the noise')
    return Vote('buy' if t > 0 else 'sell', f't {t:+.2f} on 60 bars of drift', _cap(t, 3.0))


@_add('runs-test', 'Math', 'Regime',
      'Wald–Wolfowitz on the sign of returns — do moves clump, or alternate?', 90)
def _runs_test(ind: Indicators, i: int) -> Vote | Abstain | None:
    z = quant.runs_z(ind, i, window=60)
    if z is None or i < 5:
        return Abstain('not enough signed returns to count runs')

    # The direction the series has actually been going lately — what a
    # clumping series is expected to keep doing.
    recent = ind.closes[i] - ind.closes[i - 5]
    if recent == 0:
        return Abstain('price is unchanged over five bars, so there is no direction to carry')

    if z <= -1.5:
        return Vote('buy' if recent > 0 else 'sell',
                    f'runs z {z:+.2f} — moves clump, trending', 0.3 + _cap(z + 1.5, 2.0) * 0.7)
    if z >= 1.5:
        return Vote('sell' if recent > 0 else 'buy',
                    f'runs z {z:+.2f} — moves alternate, reverting', 0.3 + _cap(z - 1.5, 2.0) * 0.7)
    return Vote('neutral', f'runs z {z:+.2f} — indistinguishable from a coin')


# ===========================================================================
# OTHER — the reads that are neither an instrument nor a statistic: the bar
#         itself, the clock, and the volatility around them
# ===========================================================================


@_add('close-position', 'Other', 'Candles', 'Where this bar closed inside its own range.', 5)
def _close_position(ind: Indicators, i: int) -> Vote | Abstain | None:
    high, low = ind.highs[i], ind.lows[i]
    if high <= low:
        return Abstain('the bar has no range — it did not trade')
    position = (ind.closes[i] - low) / (high - low)
    if 0.45 <= position <= 0.55:
        return Vote('neutral', 'closed mid-range')
    return Vote(
        'buy' if position > 0.5 else 'sell',
        f'closed at {position:.0%} of the bar',
        _cap(position - 0.5, 0.5),
    )


@_add('wick-pressure', 'Other', 'Candles',
      'Upper against lower wick over the last ten bars — which side keeps being refused.', 15)
def _wick_pressure(ind: Indicators, i: int) -> Vote | Abstain | None:
    upper = lower = 0.0
    for j in range(max(0, i - 9), i + 1):
        upper += ind.highs[j] - patterns.body_top(ind, j)
        lower += patterns.body_bottom(ind, j) - ind.lows[j]

    total = upper + lower
    if total <= 0:
        return Abstain('ten bars with no wicks at all — the series is not moving')
    if abs(upper - lower) / total < 0.1:
        return Vote('neutral', 'wicks balanced')

    # Long upper wicks are highs being refused, which is pressure downward.
    down = upper > lower
    return Vote(
        'sell' if down else 'buy',
        f'{"upper" if down else "lower"} wicks dominate — {"highs" if down else "lows"} refused',
        abs(upper - lower) / total,
    )


@_add('consecutive-closes', 'Other', 'Candles', 'A run of closes in the same direction.', 6)
def _consecutive_closes(ind: Indicators, i: int) -> Vote | Abstain | None:
    if i < 1:
        return Abstain('no previous close to compare against')
    up = ind.closes[i] > ind.closes[i - 1]
    if ind.closes[i] == ind.closes[i - 1]:
        return Vote('neutral', 'unchanged close')

    run = 1
    for j in range(i - 1, 0, -1):
        stepped_up = ind.closes[j] > ind.closes[j - 1]
        if ind.closes[j] == ind.closes[j - 1] or stepped_up != up:
            break
        run += 1

    if run < 2:
        return Vote('neutral', 'no run')
    return Vote('buy' if up else 'sell', f'{run} closes {"up" if up else "down"} in a row', _cap(run, 5))


@_add('gap-open', 'Other', 'Candles', "This bar's open against the previous close.", 20)
def _gap_open(ind: Indicators, i: int) -> Vote | Abstain | None:
    if i < 1:
        return Abstain('no previous bar to gap from')
    atr = _atr(ind, i)
    if atr is None:
        return Abstain('not enough history for an ATR to measure a gap against')

    gap = ind.opens[i] - ind.closes[i - 1]
    # Crypto and spot forex are continuous; below a tenth of a bar's range
    # this is the spread, not a gap.
    if abs(gap) < 0.1 * atr:
        return Abstain('the bar opened where the last one closed — a continuous market')
    return Vote(
        'buy' if gap > 0 else 'sell',
        f'opened {abs(gap) / atr:.1f} ATR {"above" if gap > 0 else "below"} the previous close',
        _cap(gap, 1.5 * atr),
    )


@_add('volatility-expansion', 'Other', 'Volatility',
      'Short ATR against long — is the range widening, and with which side?', 60)
def _volatility_expansion(ind: Indicators, i: int) -> Vote | Abstain | None:
    fast, slow = ind.atr(14)[i], ind.atr(50)[i]
    if not fast or not slow or i < 3:
        return Abstain('not enough history for both ATRs')

    ratio = fast / slow
    # Contraction has no direction in it. Saying so is the reading.
    if ratio < 1.1:
        return Vote('neutral', f'ATR ratio {ratio:.2f} — range contained')

    moved = ind.closes[i] - ind.closes[i - 3]
    if moved == 0:
        return Vote('neutral', f'ATR ratio {ratio:.2f} — expanding, no direction')
    return Vote(
        'buy' if moved > 0 else 'sell',
        f'ATR ratio {ratio:.2f} — expanding {"up" if moved > 0 else "down"}',
        _cap(ratio - 1, 0.6),
    )


def _bar_hours(candles: list[dict]) -> float | None:
    """Hours between bars, from the last two stamps. None if they are unusable."""
    if len(candles) < 2:
        return None
    try:
        delta = int(candles[-1]['time']) - int(candles[-2]['time'])
    except (KeyError, TypeError, ValueError):
        return None
    return delta / 3_600_000 if delta > 0 else None


def _utc(candle: dict) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(candle['time']) / 1000, tz=timezone.utc)
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return None


@_add('daily-bias', 'Other', 'Session', "Price against the day's opening price.", 20)
def _daily_bias(ind: Indicators, i: int) -> Vote | Abstain | None:
    """
    The power-of-three read: where is the day being delivered relative to where
    it opened?

    Abstains on daily bars and above, where "the day's open" is this bar's own
    open and the question answers itself — that read already exists as
    `close-position`.
    """
    spacing = _bar_hours(ind.candles[: i + 1])
    if spacing is None:
        return Abstain('the candles carry no usable timestamps')
    if spacing >= 24:
        return Abstain('daily bars and above — this bar IS the day, so there is nothing to compare')

    now = _utc(ind.candles[i])
    atr = _atr(ind, i)
    if now is None or atr is None:
        return Abstain('no timestamp or no ATR on this bar')

    start = i
    for j in range(i, max(-1, i - 400), -1):
        moment = _utc(ind.candles[j])
        if moment is None or moment.date() != now.date():
            break
        start = j

    if start == i:
        return Abstain('this is the first bar of the day — the day has not opened yet')

    opened = ind.opens[start]
    moved = ind.closes[i] - opened
    if abs(moved) < 0.1 * atr:
        return Vote('neutral', 'unchanged on the day')
    return Vote(
        'buy' if moved > 0 else 'sell',
        f'{abs(moved) / atr:.1f} ATR {"above" if moved > 0 else "below"} the day open {opened:.2f}',
        _cap(moved, 3 * atr),
    )


#: UTC hours each session runs. Boundaries are the conventional ones and they
#: are ours in the sense everything else here is: no source in the vault gives
#: a clock, and these are the hours the desks are actually open.
SESSIONS = (
    ('Asia', 0, 7),
    ('London', 7, 13),
    ('New York', 13, 21),
    ('after hours', 21, 24),
)


@_add('session-drift', 'Other', 'Session', 'How the current session has gone so far.', 20)
def _session_drift(ind: Indicators, i: int) -> Vote | Abstain | None:
    spacing = _bar_hours(ind.candles[: i + 1])
    if spacing is None:
        return Abstain('the candles carry no usable timestamps')
    if spacing > 4:
        return Abstain('bars longer than 4h — a session is not a meaningful unit here')

    now = _utc(ind.candles[i])
    atr = _atr(ind, i)
    if now is None or atr is None:
        return Abstain('no timestamp or no ATR on this bar')

    name = next((n for n, start, end in SESSIONS if start <= now.hour < end), None)
    if name is None:
        return Abstain('this bar falls outside every named session')
    start_hour = next(start for n, start, end in SESSIONS if n == name)

    first = i
    for j in range(i, max(-1, i - 200), -1):
        moment = _utc(ind.candles[j])
        if moment is None or moment.date() != now.date() or moment.hour < start_hour:
            break
        first = j

    if first == i:
        return Abstain('this is the first bar of the session — it has not gone anywhere yet')

    moved = ind.closes[i] - ind.opens[first]
    if abs(moved) < 0.1 * atr:
        return Vote('neutral', f'{name} session flat so far')
    return Vote(
        'buy' if moved > 0 else 'sell',
        f'{name} session {abs(moved) / atr:.1f} ATR {"up" if moved > 0 else "down"} so far',
        _cap(moved, 2 * atr),
    )


def last_traded(candles: list[dict]) -> int:
    """
    The newest bar that actually traded.

    A feed pads. Yahoo's series for a closed market ends in a run of candles
    whose open, high, low and close are all the last print and whose volume is
    zero — six of them on a Friday-night forex chart. They are placeholders for
    periods that have not traded, and reading one is reading nothing: the bar
    has no range, so `close-position` has nothing to divide by, `displacement`
    sees a candle that is neither up nor down, `order-block` cannot find a
    close beyond anything, and a third of the deck goes quiet at once. That is
    exactly the symptom this looked like from the outside — "most of the
    strategies are not working" — and it was one bad bar, not thirty bad
    strategies.

    So the reading is taken on the last bar with a range, and the payload says
    which bar that was and how far back it is. A dial reading a stale bar and
    saying so is honest; a dial reading a bar that never existed is not.
    """
    for j in range(len(candles) - 1, -1, -1):
        candle = candles[j]
        try:
            if float(candle['high']) > float(candle['low']):
                return j
        except (KeyError, TypeError, ValueError):
            continue
    return max(0, len(candles) - 1)


def listing() -> list[dict]:
    return [s.to_dict() for s in DIAL_STRATEGIES.values()]


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

#: Score thresholds, low to high. TradingView's own five bands, and the same
#: cut points, so a reading here means what it means there.
BANDS = (
    (-0.5, 'Strong sell'),
    (-0.1, 'Sell'),
    (0.1, 'Neutral'),
    (0.5, 'Buy'),
)


def label_for(score: float) -> str:
    for edge, name in BANDS:
        if score < edge:
            return name
    return 'Strong buy'


@dataclass
class Gauge:
    """One dial: a name, where the needle sits, and what put it there."""

    name: str
    score: float
    votes: list[dict] = field(default_factory=list)
    buy: int = 0
    sell: int = 0
    neutral: int = 0

    def to_dict(self) -> dict:
        return {
            'name': self.name,
            'score': round(self.score, 4),
            'label': label_for(self.score),
            'counts': {'buy': self.buy, 'sell': self.sell, 'neutral': self.neutral},
            'votes': self.votes,
        }


def _tally(name: str, votes: list[dict]) -> Gauge:
    counted = [v for v in votes if v['direction'] in ('buy', 'sell', 'neutral')]
    score = sum(v['strength'] for v in counted) / len(counted) if counted else 0.0
    return Gauge(
        name=name,
        score=score,
        votes=votes,
        buy=sum(1 for v in counted if v['direction'] == 'buy'),
        sell=sum(1 for v in counted if v['direction'] == 'sell'),
        neutral=sum(1 for v in counted if v['direction'] == 'neutral'),
    )


def read(candles: list[dict], at: int | None = None) -> dict:
    """
    Every registered strategy's opinion of one bar, gathered into categories.

    `at` defaults to the last bar, which on a live series is the bar still
    forming — the same bar TradingView reads, and the reason the reading moves
    while you watch it. The bar's timestamp goes back in the payload so the
    caller can say which bar it was rather than implying it was final.

    The payload carries BOTH the flat list of readings and the gauges built
    from them. The list is the primary thing: it holds every registered
    strategy, including the ones that abstained and the ones that are not warm
    yet, because a page that lets a reader switch a dial off has to show the
    dial in order to be switched off. The gauges are what those readings come
    to with everything switched on, which is what the model is handed.
    """
    if not candles:
        return {
            'ok': False,
            'error': 'no candles',
            'strategies': len(DIAL_STRATEGIES),
            'categories': list(CATEGORIES),
            'dials': [],
            'gauges': [],
        }

    # Default to the newest bar that has a range rather than the newest bar in
    # the array — see `last_traded`. An explicit `at` is honoured as given,
    # because a caller stepping back through history means the bar it named.
    index = last_traded(candles) if at is None else at
    if not 0 <= index < len(candles):
        return {
            'ok': False,
            'error': f'bar {index} is outside the {len(candles)} loaded',
            'categories': list(CATEGORIES),
            'dials': [],
            'gauges': [],
        }

    bar = candles[index]
    head = {
        'ok': True,
        'strategies': len(DIAL_STRATEGIES),
        'categories': list(CATEGORIES),
        'bars': len(candles),
        'at': index,
        'bar_time': bar.get('time'),
        'price': bar.get('close'),
        # How many placeholder bars were skipped to find one that traded. Zero
        # on a live market; six on a forex chart over the weekend.
        'skipped': len(candles) - 1 - index,
    }

    # No strategies: say so, and return no gauges at all. A Summary needle
    # sitting at Neutral would be a reading nobody took.
    if not DIAL_STRATEGIES:
        return {
            **head,
            'empty': True,
            'dials': [],
            'gauges': [],
            'note': 'no dial strategies are registered — nothing has been read',
        }

    ind = Indicators(candles)

    readings: list[dict] = []
    abstained: list[dict] = []
    #: category -> votes, in registration order so the dials keep a stable
    #: arrangement between reads.
    by_category: dict[str, list[dict]] = {}

    for strategy in DIAL_STRATEGIES.values():
        entry = {
            'name': strategy.name,
            'category': strategy.category,
            'group': strategy.group,
            'description': strategy.description,
        }

        if index < strategy.warmup:
            reason = f'needs {strategy.warmup} bars, has {index + 1}'
            readings.append({**entry, 'direction': None, 'reason': reason})
            abstained.append({**entry, 'reason': reason})
            continue

        try:
            vote = strategy.read(ind, index)
        except Exception as err:  # noqa: BLE001 — one bad strategy is not an outage
            reason = f'errored: {err}'
            readings.append({**entry, 'direction': None, 'reason': reason})
            abstained.append({**entry, 'reason': reason})
            continue

        # An abstention: the strategy looked and had no opinion. It is kept out
        # of the average rather than counted as Neutral, because "no view" and
        # "the view is neutral" are different readings. `None` and `Abstain`
        # mean the same thing; `Abstain` can say why, and a reader looking at a
        # quiet dial deserves to know whether it is quiet or broken.
        if vote is None or isinstance(vote, Abstain):
            reason = vote.reason if isinstance(vote, Abstain) else 'no opinion on this bar'
            readings.append({**entry, 'direction': None, 'reason': reason})
            abstained.append({**entry, 'reason': reason})
            continue

        reading = {
            **entry,
            'direction': vote.direction,
            'score': vote.score,
            'strength': round(vote.value, 4),
            'note': vote.note,
        }
        readings.append(reading)
        by_category.setdefault(strategy.category, []).append(reading)

    # Categories in their declared order, so the page draws them the same way
    # every time regardless of which happened to have a vote first.
    groups = [_tally(name, by_category[name]) for name in CATEGORIES if name in by_category]

    # Every strategy abstained. Same reasoning as the empty registry: report it
    # rather than averaging nothing into a confident-looking Neutral.
    if not groups:
        return {
            **head,
            'empty': True,
            'dials': readings,
            'gauges': [],
            'abstained': abstained,
            'note': 'every strategy abstained on this bar',
        }

    summary = Gauge(
        name=SUMMARY,
        score=sum(g.score for g in groups) / len(groups),
        buy=sum(g.buy for g in groups),
        sell=sum(g.sell for g in groups),
        neutral=sum(g.neutral for g in groups),
    )

    return {
        **head,
        'empty': False,
        'dials': readings,
        # Summary first — the page renders it large and the categories below it.
        'gauges': [summary.to_dict(), *(g.to_dict() for g in groups)],
        'abstained': abstained,
    }


def describe(payload: dict) -> str:
    """
    The reading as prose, for the block handed to the model.

    Written as an instrument report, not a recommendation: what each dial says
    and what put it there. The model is being asked to summarise the chart, and
    it should be reading these numbers rather than inventing its own.
    """
    if not payload.get('ok'):
        return f'DIALS — unavailable ({payload.get("error", "unknown error")}).'

    if payload.get('empty'):
        return (
            'DIALS — no reading. '
            f'{payload.get("note", "nothing registered")}. '
            'Do not describe the dials as neutral or as showing anything at all; '
            'say that no strategies have been loaded into them yet.'
        )

    skipped = payload.get('skipped') or 0
    when = (
        f'the last bar that traded, {skipped} bar(s) back — the market has been closed since'
        if skipped
        else 'the last bar'
    )

    lines = [
        f'DIALS — {payload["strategies"]} strategies read on {when} '
        f'({payload["bars"]} bars loaded, price {payload.get("price")}):'
    ]

    for gauge in payload['gauges']:
        counts = gauge['counts']
        lines.append(
            f'- {gauge["name"]}: {gauge["label"]} (score {gauge["score"]:+.2f}; '
            f'{counts["buy"]} buy / {counts["neutral"]} neutral / {counts["sell"]} sell)'
        )
        for vote in gauge.get('votes', []):
            note = f' — {vote["note"]}' if vote.get('note') else ''
            lines.append(f'    · {vote["name"]}: {vote["direction"]}{note}')

    if payload.get('abstained'):
        lines.append(
            f'{len(payload["abstained"])} strategies abstained and are excluded from every average.'
        )

    return '\n'.join(lines)
