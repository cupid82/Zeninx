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
                    only ever asked "long or short, right now", and twenty of
                    them averaged is the needle.

That difference is why this is a separate registry rather than a reuse of
`SYSTEMS`. A system that has not triggered on this bar is silent, and silence is
the normal case — a breakout system says nothing on 99% of bars. A dial that
says nothing 99% of the time is a broken dial. The two answer different
questions and a strategy written for one does not mean the same thing in the
other.

WHAT IS REGISTERED HERE. The reads that the vault's strategies are built out
of, each reduced to the one question a dial is allowed to ask. A dial cannot
say "wait for the retest" or "stop below the block" — it says buy, sell or
neutral, and the needle is the average.

That reduction is lossy on purpose and it is worth being clear about what is
lost: `systems.py` holds the tradeable form of these ideas, with the levels and
the gates. A dial pointing at Buy is not a setup and does not become one by
pointing harder.

Every reading is still allowed to abstain. `None` means the strategy looked and
had no opinion, and it is kept out of the average rather than counted as
Neutral — "no view" and "the view is neutral" are different readings, and
averaging the first into the second is how a dial ends up confident about a
chart nobody could read.

Adding another is a single entry:

    def _my_read(ind: Indicators, i: int) -> Vote | None:
        fast, slow = ind.ema(20)[i], ind.ema(50)[i]
        if None in (fast, slow):
            return None
        return Vote('buy' if fast > slow else 'sell', f'20 EMA {"over" if fast > slow else "under"} 50')

    DIAL_STRATEGIES['ema-stack'] = DialStrategy(
        name='ema-stack',
        group='Moving Averages',
        description='20 EMA against the 50.',
        warmup=50,
        read=_my_read,
    )

The group string is the only layout the page has. Groups appear as their own
dials, in first-seen order, underneath the Summary — so the arrangement in the
UI follows from what is registered here and there is no second list to keep in
step.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import patterns
from .indicators import Indicators


#: The dial that is always present, however the groups come out. Named rather
#: than hardcoded in the page so both ends agree on the spelling.
SUMMARY = 'Summary'


@dataclass
class Vote:
    """One strategy's opinion of one bar. A direction, and why."""

    direction: str  # 'buy' | 'sell' | 'neutral'
    note: str = ''

    #: buy +1, sell -1, neutral 0. Averaged into the needle.
    @property
    def score(self) -> int:
        return {'buy': 1, 'sell': -1}.get(self.direction, 0)


@dataclass
class DialStrategy:
    name: str
    #: Which dial this feeds. Any string; each distinct one becomes a dial.
    group: str
    description: str
    #: Bars of history before the reading means anything. Below this the
    #: strategy abstains rather than voting off a half-warm indicator.
    warmup: int
    read: Callable[[Indicators, int], Vote | None]

    def to_dict(self) -> dict:
        return {
            'name': self.name,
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
    DIAL_STRATEGIES[strategy.name] = strategy
    return strategy


def _add(name: str, group: str, description: str, warmup: int):
    """Decorator form, so a read and its registration stay in one place."""

    def wrap(read):
        register(DialStrategy(name=name, group=group, description=description,
                              warmup=warmup, read=read))
        return read

    return wrap


# -- Trend ------------------------------------------------------------------


@_add('ema-stack', 'Trend', '20 EMA against the 50.', 60)
def _ema_stack(ind: Indicators, i: int) -> Vote | None:
    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    if fast is None or slow is None:
        return None
    if fast == slow:
        return Vote('neutral', 'stacked flat')
    up = fast > slow
    return Vote('buy' if up else 'sell', f'20 EMA {"over" if up else "under"} the 50')


@_add('ema-200', 'Trend', 'Price against the 200 EMA.', 210)
def _ema_200(ind: Indicators, i: int) -> Vote | None:
    slow = ind.ema(200)[i]
    if slow is None:
        return None
    close = ind.closes[i]
    return Vote('buy' if close > slow else 'sell', f'price {"above" if close > slow else "below"} the 200 EMA')


@_add('adx-direction', 'Trend', 'Directional movement, but only when ADX says there is a trend.', 40)
def _adx_direction(ind: Indicators, i: int) -> Vote | None:
    adx, pdi, mdi = (series[i] for series in ind.adx(14))
    if None in (adx, pdi, mdi):
        return None
    # Below 20 this is a range and DMI is describing noise. Abstaining is
    # honest; voting neutral would drag a real trend read toward the middle.
    if adx < 20:
        return None
    return Vote('buy' if pdi > mdi else 'sell', f'ADX {adx:.0f}, {"+DI" if pdi > mdi else "-DI"} leading')


# -- Structure --------------------------------------------------------------


@_add('market-structure', 'Structure', 'The last break of structure, and whether it went with the trend.', 90)
def _market_structure(ind: Indicators, i: int) -> Vote | None:
    # A break is an event, and a dial is asked every bar — so walk back to the
    # most recent one and report the state it left behind.
    for j in range(i, max(0, i - 30), -1):
        shift = patterns.structure_shift(ind, j)
        if shift:
            bullish = shift.startswith('bullish')
            return Vote('buy' if bullish else 'sell', f'last break was a {shift.replace("-", " ")}')
    return None


@_add('range-position', 'Structure', 'Where price sits between the recent swing high and low.', 60)
def _range_position(ind: Indicators, i: int) -> Vote | None:
    high, low = ind.swing_high(i, span=3), ind.swing_low(i, span=3)
    if high is None or low is None or high <= low:
        return None
    position = (ind.closes[i] - low) / (high - low)
    if position > 0.66:
        return Vote('sell', f'{position:.0%} of the range — premium')
    if position < 0.34:
        return Vote('buy', f'{position:.0%} of the range — discount')
    return Vote('neutral', f'{position:.0%} of the range — equilibrium')


# -- Liquidity --------------------------------------------------------------


@_add('sweep', 'Liquidity', 'A pool taken and rejected in the last few bars.', 90)
def _sweep(ind: Indicators, i: int) -> Vote | None:
    swept = patterns.sweep(ind, i)
    if swept is None:
        return None
    # A high taken and rejected points down, and the reverse. The direction is
    # away from the side that was run.
    down = swept.side == 'buy'
    return Vote('sell' if down else 'buy',
                f'{"buy" if down else "sell"} side swept at {swept.level:.2f}, {swept.depth_atr:.1f} ATR deep')


@_add('equal-pools', 'Liquidity', 'Which pool of relative equals is nearer — that is the draw.', 90)
def _equal_pools(ind: Indicators, i: int) -> Vote | None:
    highs = patterns.relative_equal_highs(ind, i)
    lows = patterns.relative_equal_lows(ind, i)
    close = ind.closes[i]

    if highs is None and lows is None:
        return None
    if highs is None:
        return Vote('sell', f'only a sell-side pool, at {lows:.2f}')
    if lows is None:
        return Vote('buy', f'only a buy-side pool, at {highs:.2f}')

    # Price is drawn to liquidity, so the nearer pool is the likelier draw.
    up, down = abs(highs - close), abs(close - lows)
    if up == down:
        return Vote('neutral', 'pools equidistant')
    return Vote('buy' if up < down else 'sell',
                f'nearer pool is the {"buy" if up < down else "sell"} side')


# -- Imbalance --------------------------------------------------------------


@_add('open-gaps', 'Imbalance', 'Unfilled fair value gaps above versus below.', 90)
def _open_gaps(ind: Indicators, i: int) -> Vote | None:
    close = ind.closes[i]
    gaps = patterns.open_gaps(ind, i, lookback=60)
    if not gaps:
        return None

    above = sum(1 for g in gaps if g.low > close)
    below = sum(1 for g in gaps if g.high < close)
    if above == below:
        return Vote('neutral', f'{above} above, {below} below')
    # An unfilled gap is unfinished business and price tends toward it.
    return Vote('buy' if above > below else 'sell', f'{above} gap(s) above, {below} below')


@_add('rebalance', 'Imbalance', 'An oversized candle immediately rebalanced — a continuation tell.', 40)
def _rebalance(ind: Indicators, i: int) -> Vote | None:
    signal = patterns.immediate_rebalance(ind, i)
    if signal is None:
        return None
    return Vote('sell' if signal == 'bearish' else 'buy', f'{signal} immediate rebalance')


@_add('volume-imbalance', 'Imbalance', 'Two adjacent candles whose bodies do not touch.', 20)
def _volume_imbalance(ind: Indicators, i: int) -> Vote | None:
    band = patterns.volume_imbalance(ind, i)
    if band is None:
        return None
    low, high = band
    # The gap opens in the direction price is being delivered.
    up = ind.closes[i] >= high
    return Vote('buy' if up else 'sell', f'volume imbalance {low:.2f}-{high:.2f}')


# -- Order blocks -----------------------------------------------------------


@_add('order-block', 'Order blocks', 'The nearer validated order block, and which way it faces.', 90)
def _order_block(ind: Indicators, i: int) -> Vote | None:
    close = ind.closes[i]
    bullish = patterns.order_block(ind, i, 'bullish')
    bearish = patterns.order_block(ind, i, 'bearish')

    if bullish is None and bearish is None:
        return None
    if bearish is None:
        return Vote('buy', f'bullish block at {bullish.anchor:.2f}')
    if bullish is None:
        return Vote('sell', f'bearish block at {bearish.anchor:.2f}')

    up, down = abs(close - bullish.anchor), abs(close - bearish.anchor)
    if up == down:
        return Vote('neutral', 'blocks equidistant')
    return Vote('buy' if up < down else 'sell',
                f'nearer block is {"bullish" if up < down else "bearish"}')


# -- Value ------------------------------------------------------------------


@_add('vwap-condition', 'Value', 'The value-area condition: discovery, balance, or unclear.', 150)
def _vwap_condition(ind: Indicators, i: int) -> Vote | None:
    state = patterns.condition(ind, i)
    if state == 'discovery_up':
        return Vote('buy', 'acceptance above value — discovery up')
    if state == 'discovery_down':
        return Vote('sell', 'acceptance below value — discovery down')
    if state == 'balanced':
        return Vote('neutral', 'rotating inside value — balanced')
    # no_clear_condition is a real answer and the most common one. It is an
    # abstention rather than a neutral vote, for the reason in the docstring.
    return None


@_add('vwap-side', 'Value', 'Price against rolling VWAP.', 150)
def _vwap_side(ind: Indicators, i: int) -> Vote | None:
    bands = patterns.vwap_bands(ind, i)
    if bands is None:
        return None
    _, vwap, _ = bands
    close = ind.closes[i]
    if close == vwap:
        return Vote('neutral', 'at VWAP')
    return Vote('buy' if close > vwap else 'sell', f'{"above" if close > vwap else "below"} VWAP {vwap:.2f}')


# -- Momentum ---------------------------------------------------------------


@_add('rsi', 'Momentum', 'RSI(14) against its midline.', 30)
def _rsi(ind: Indicators, i: int) -> Vote | None:
    value = ind.rsi(14)[i]
    if value is None:
        return None
    if value >= 70:
        return Vote('sell', f'RSI {value:.0f} — overbought')
    if value <= 30:
        return Vote('buy', f'RSI {value:.0f} — oversold')
    if 45 <= value <= 55:
        return Vote('neutral', f'RSI {value:.0f}')
    return Vote('buy' if value > 55 else 'sell', f'RSI {value:.0f}')


@_add('momentum-20', 'Momentum', 'Close against where it was 20 bars ago.', 25)
def _momentum_20(ind: Indicators, i: int) -> Vote | None:
    if i < 20:
        return None
    then, now = ind.closes[i - 20], ind.closes[i]
    if then <= 0:
        return None
    change = (now - then) / then
    if abs(change) < 0.001:
        return Vote('neutral', 'flat over 20 bars')
    return Vote('buy' if change > 0 else 'sell', f'{change:+.2%} over 20 bars')


# -- Regime -----------------------------------------------------------------


@_add('ar1-regime', 'Regime', 'AR(1) on log returns: momentum, mean reverting, or neither.', 150)
def _ar1_regime(ind: Indicators, i: int) -> Vote | None:
    """
    The regime read decides which *family* of setup applies, so it votes with
    the trend under momentum and against it under mean reversion.

    A neutral label is an abstention. The whole point of the deadband and the
    R-squared floor is that a signed coefficient explaining nothing is noise
    wearing a regime name, and it should not reach the needle at all.
    """
    label = patterns.ar1_label(ind, i)
    if label == 'neutral':
        return None

    fast, slow = ind.ema(20)[i], ind.ema(50)[i]
    if fast is None or slow is None:
        return None

    trending_up = fast > slow
    if label == 'momentum':
        return Vote('buy' if trending_up else 'sell', 'momentum regime — with the trend')
    return Vote('sell' if trending_up else 'buy', 'mean-reverting regime — against the trend')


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
    score = sum(v['score'] for v in counted) / len(counted) if counted else 0.0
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
    Every registered strategy's opinion of one bar, grouped into dials.

    `at` defaults to the last bar, which on a live series is the bar still
    forming — the same bar TradingView reads, and the reason the reading moves
    while you watch it. The bar's timestamp goes back in the payload so the
    caller can say which bar it was rather than implying it was final.

    Summary is the mean of the *group* scores, not of every vote. Groups are
    how the strategies are organised into ideas, and a group of fifteen
    oscillators should not outvote a group of three trend reads purely by being
    more numerous — that is TradingView's arrangement and it is the reason the
    Summary needle sits between the two below it.
    """
    if not candles:
        return {
            'ok': False,
            'error': 'no candles',
            'strategies': len(DIAL_STRATEGIES),
            'gauges': [],
        }

    index = len(candles) - 1 if at is None else at
    if not 0 <= index < len(candles):
        return {'ok': False, 'error': f'bar {index} is outside the {len(candles)} loaded', 'gauges': []}

    bar = candles[index]

    # No strategies: say so, and return no gauges at all. A Summary needle
    # sitting at Neutral would be a reading nobody took.
    if not DIAL_STRATEGIES:
        return {
            'ok': True,
            'empty': True,
            'strategies': 0,
            'bars': len(candles),
            'at': index,
            'bar_time': bar.get('time'),
            'price': bar.get('close'),
            'gauges': [],
            'note': 'no dial strategies are registered — nothing has been read',
        }

    ind = Indicators(candles)

    #: group -> votes, in first-registered order so the dials keep a stable
    #: left-to-right arrangement between reads.
    by_group: dict[str, list[dict]] = {}
    abstained: list[dict] = []

    for strategy in DIAL_STRATEGIES.values():
        entry = {'name': strategy.name, 'group': strategy.group}

        if index < strategy.warmup:
            abstained.append({**entry, 'reason': f'needs {strategy.warmup} bars, has {index + 1}'})
            continue

        try:
            vote = strategy.read(ind, index)
        except Exception as err:  # noqa: BLE001 — one bad strategy is not an outage
            abstained.append({**entry, 'reason': f'errored: {err}'})
            continue

        # None is an abstention: the strategy looked and had no opinion. It is
        # kept out of the average rather than counted as Neutral, because
        # "no view" and "the view is neutral" are different readings.
        if vote is None:
            abstained.append({**entry, 'reason': 'no opinion on this bar'})
            continue

        by_group.setdefault(strategy.group, []).append(
            {**entry, 'direction': vote.direction, 'score': vote.score, 'note': vote.note}
        )

    groups = [_tally(name, votes) for name, votes in by_group.items()]

    # Every strategy abstained. Same reasoning as the empty registry: report it
    # rather than averaging nothing into a confident-looking Neutral.
    if not groups:
        return {
            'ok': True,
            'empty': True,
            'strategies': len(DIAL_STRATEGIES),
            'bars': len(candles),
            'at': index,
            'bar_time': bar.get('time'),
            'price': bar.get('close'),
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
        'ok': True,
        'empty': False,
        'strategies': len(DIAL_STRATEGIES),
        'bars': len(candles),
        'at': index,
        'bar_time': bar.get('time'),
        'price': bar.get('close'),
        # Summary first — the page renders it large and the rest in a row below.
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

    lines = [
        f'DIALS — {payload["strategies"]} strategies read on the last bar '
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
