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

THE REGISTRY BELOW IS EMPTY ON PURPOSE.

Nothing is invented here. `DIAL_STRATEGIES` is empty until real strategies are
added to it, and every layer above — the service, the Node route, the page —
handles that emptiness as a first-class state: the needle does not sit at
Neutral pretending to have read something, it reports that it has nothing to
read. A dial that reads zero strategies and shows "Neutral" is worse than no
dial at all, because Neutral is itself a market opinion.

Adding one, when the strategies arrive, is a single entry:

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
# The registry. Yours go here — see the module docstring.
# ---------------------------------------------------------------------------

DIAL_STRATEGIES: dict[str, DialStrategy] = {}


def register(strategy: DialStrategy) -> DialStrategy:
    """Add a strategy to the registry, refusing to silently replace one."""
    if strategy.name in DIAL_STRATEGIES:
        raise KeyError(f'a dial strategy called "{strategy.name}" is already registered')
    DIAL_STRATEGIES[strategy.name] = strategy
    return strategy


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
