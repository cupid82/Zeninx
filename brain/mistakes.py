"""
What went wrong, named precisely enough to fix.

"That trade was bad" teaches nothing. "You were up 1.8R and closed at −1R" is a
specific, checkable failure with a specific remedy, and it is the difference
between a journal and a coach.

Every detector here fires on facts already in the record — MAE, MFE, exit
reason, planned R:R, timestamps — so nothing depends on the model's own account
of what it was thinking. Self-reported reasoning is the least reliable data in
any trading journal; excursions are the most reliable, because the market wrote
them.

A detector firing is not yet a lesson. It is one observation. Turning repeated
observations into a rule the model reads is rules.py's job, and it only happens
once the pattern survives a permutation test.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import config
from .models import Mistake, Trade, parse_time


@dataclass(frozen=True)
class MistakeType:
    """A detector, and what the brain should say when it keeps firing."""

    code: str
    label: str
    #: What it means, for the report and for the user reading the rule book.
    meaning: str
    #: The instruction this becomes if the evidence holds up. Formatted with
    #: `scope` (e.g. "on XAUUSD") and `n`.
    prescription: str
    #: True when the mistake is about management rather than selection —
    #: worth separating because they are fixed in completely different ways.
    management: bool = False


TYPES: dict[str, MistakeType] = {
    'broke_rules': MistakeType(
        code='broke_rules',
        label='traded outside its own rules',
        meaning=(
            'The model marked the trade as not following its rules. Adherence below 90% '
            'makes every other number on this page meaningless — an expectancy measured '
            'across trades you did not mean to take is not measuring your system.'
        ),
        prescription=(
            'Rule adherence {scope} is the first thing to fix — {n} trades were taken outside '
            'the rules. Before opening anything, name the rule that permits it. If you cannot '
            'name one, the answer is "none".'
        ),
    ),
    'gave_back_winner': MistakeType(
        code='gave_back_winner',
        label='gave back a winner',
        meaning=(
            'Price paid by at least {threshold}R and the trade still closed at or below '
            'breakeven. The read was right; the exit was wrong.'
        ),
        prescription=(
            'Take something off {scope} once price pays {threshold}R — {n} trades reached that '
            'and closed flat or worse. Move the stop to entry at +1R at the latest.'
        ),
        management=True,
    ),
    'stop_too_tight': MistakeType(
        code='stop_too_tight',
        label='stopped out of a trade that then worked',
        meaning=(
            'Stopped out after being at least 1R in front. Either the stop was placed inside '
            'the noise, or the entry was too early and the stop paid for it.'
        ),
        prescription=(
            'Stops {scope} are inside the noise — {n} trades went 1R in favour and then stopped '
            'out. Place the stop beyond the swing that would actually prove the idea wrong, '
            'and let the size come down to pay for it.'
        ),
        management=True,
    ),
    'no_target': MistakeType(
        code='no_target',
        label='opened without a target',
        meaning=(
            'No target price. Without one there is no planned R:R, so the trade cannot be '
            'judged against its own plan — only against its outcome, which is the one thing '
            'that teaches nothing.'
        ),
        prescription=(
            'Every entry {scope} needs a target at the time it is opened — {n} were opened '
            'without one. A trade with no target is a position, not a plan.'
        ),
    ),
    'poor_rr': MistakeType(
        code='poor_rr',
        label='took a trade paying less than 1R',
        meaning=(
            'Planned reward:risk below {threshold}. That needs a hit rate above 50% just to '
            'break even before costs, and almost nothing sustains one.'
        ),
        prescription=(
            'Do not open {scope} below {threshold}R planned — {n} trades did, and the hit rate '
            'needed to make that pay is not there.'
        ),
    ),
    'near_miss_win': MistakeType(
        code='near_miss_win',
        label='won from a near-stop-out',
        meaning=(
            'Won, but drew down past {threshold}R first. The result flatters the decision: the '
            'same entry on a slightly worse tick is a loss, and this one should not be '
            'reinforced.'
        ),
        prescription=(
            'Entries {scope} are early — {n} winners first went {threshold}R against, which is '
            'a losing trade on a worse fill. Wait for the confirmation rather than the level.'
        ),
    ),
    'revenge_entry': MistakeType(
        code='revenge_entry',
        label='re-entered straight after a loss',
        meaning=(
            'Opened within {threshold} minutes of a loss closing. Not proof of anything on its '
            'own, but as a cohort these tend to be the worst trades in any record.'
        ),
        prescription=(
            'Stand down for {threshold} minutes after a loss {scope} — {n} trades opened inside '
            'that window and they cost more than they made.'
        ),
    ),
    'overtrading': MistakeType(
        code='overtrading',
        label='traded a burst',
        meaning=(
            'One of several trades opened in quick succession whose combined result was '
            'negative. Frequency rising while expectancy falls is the signature of looking '
            'for action rather than for setups.'
        ),
        prescription=(
            'Cap it {scope}: bursts of trades in a short window lost money across {n} entries. '
            'Most runs should open nothing.'
        ),
    ),
}


# ---------------------------------------------------------------------------
# Detectors
# ---------------------------------------------------------------------------


def _mistake(trade: Trade, code: str, detail: str, cost_r: float | None = None) -> Mistake:
    return Mistake(
        trade_id=trade.id,
        code=code,
        detail=detail,
        symbol=trade.symbol,
        setup_tag=trade.setup_tag,
        at=trade.closed_at,
        cost_r=None if cost_r is None else round(cost_r, 3),
    )


def _broke_rules(trades: list[Trade]) -> list[Mistake]:
    return [
        _mistake(t, 'broke_rules', f'marked as outside its rules, closed {t.r_multiple:+.2f}R')
        for t in trades
        if not t.followed_rules
    ]


def _gave_back_winner(trades: list[Trade]) -> list[Mistake]:
    out = []
    for t in trades:
        if t.mfe >= config.GAVE_BACK_R and t.r_multiple <= 0:
            out.append(
                _mistake(
                    t,
                    'gave_back_winner',
                    f'reached +{t.mfe:.2f}R then closed {t.r_multiple:+.2f}R ({t.exit_reason})',
                    cost_r=t.mfe - t.r_multiple,
                )
            )
    return out


def _stop_too_tight(trades: list[Trade]) -> list[Mistake]:
    out = []
    for t in trades:
        # Only when the stop did the closing. A manual close at −0.4R after a
        # 1R excursion is a different mistake, and it is caught above.
        if t.exit_reason == 'stop' and t.mfe >= 1.0 and t.r_multiple < 0:
            out.append(
                _mistake(
                    t,
                    'stop_too_tight',
                    f'went +{t.mfe:.2f}R in favour, then stopped out at {t.r_multiple:+.2f}R',
                    cost_r=t.mfe - t.r_multiple,
                )
            )
    return out


def _no_target(trades: list[Trade]) -> list[Mistake]:
    return [
        _mistake(t, 'no_target', f'opened with no target, closed {t.r_multiple:+.2f}R')
        for t in trades
        if t.target_price is None
    ]


def _poor_rr(trades: list[Trade]) -> list[Mistake]:
    return [
        _mistake(t, 'poor_rr', f'planned only {t.planned_rr}R of reward for 1R of risk')
        for t in trades
        if t.planned_rr is not None and t.planned_rr < config.MIN_PLANNED_RR
    ]


def _near_miss_win(trades: list[Trade]) -> list[Mistake]:
    out = []
    for t in trades:
        if t.r_multiple > 0 and t.mae <= -config.NEAR_MISS_R:
            out.append(
                _mistake(
                    t,
                    'near_miss_win',
                    f'won {t.r_multiple:+.2f}R but first drew down to {t.mae:.2f}R',
                )
            )
    return out


def _revenge_entry(trades: list[Trade]) -> list[Mistake]:
    """
    Trades opened in the shadow of a loss.

    Needs the whole list in time order, so it lives here rather than as a
    per-trade predicate. Only losses count as the trigger: opening quickly after
    a win is momentum, not tilt.
    """
    losses = sorted(
        ((t.closed, t) for t in trades if t.r_multiple < 0 and t.closed),
        key=lambda pair: pair[0],
    )
    if not losses:
        return []

    window = config.REVENGE_MINUTES * 60
    out = []

    for trade in trades:
        opened = trade.opened
        if not opened:
            continue

        for closed_at, loser in losses:
            if loser.id == trade.id:
                continue
            gap = (opened - closed_at).total_seconds()
            if 0 <= gap <= window:
                out.append(
                    _mistake(
                        trade,
                        'revenge_entry',
                        f'opened {gap / 60:.0f} min after {loser.symbol} closed '
                        f'{loser.r_multiple:+.2f}R',
                    )
                )
                break

    return out


def _overtrading(trades: list[Trade]) -> list[Mistake]:
    """
    Clusters of entries whose combined result was negative.

    A burst is three or more trades opened inside one hour. Judged on the total
    R of the cluster rather than each trade, because one good trade inside a bad
    burst does not make the burst good.
    """
    dated = sorted(((t.opened, t) for t in trades if t.opened), key=lambda pair: pair[0])
    if len(dated) < 3:
        return []

    out = []
    seen: set[str] = set()

    for i in range(len(dated) - 2):
        start = dated[i][0]
        cluster = [t for at, t in dated[i:] if (at - start).total_seconds() <= 3600]

        if len(cluster) < 3:
            continue
        if sum(t.r_multiple for t in cluster) >= 0:
            continue

        total = sum(t.r_multiple for t in cluster)
        for trade in cluster:
            if trade.id in seen:
                continue
            seen.add(trade.id)
            out.append(
                _mistake(
                    trade,
                    'overtrading',
                    f'one of {len(cluster)} trades inside an hour, {total:+.2f}R combined',
                )
            )

    return out


DETECTORS: tuple[Callable[[list[Trade]], list[Mistake]], ...] = (
    _broke_rules,
    _gave_back_winner,
    _stop_too_tight,
    _no_target,
    _poor_rr,
    _near_miss_win,
    _revenge_entry,
    _overtrading,
)


def detect(trades: list[Trade]) -> list[Mistake]:
    """Run every detector. One trade can carry several mistakes."""
    found: list[Mistake] = []
    for detector in DETECTORS:
        found.extend(detector(trades))

    order = {t.id: i for i, t in enumerate(trades)}
    found.sort(key=lambda m: (order.get(m.trade_id, 0), m.code))
    return found


def tally(found: list[Mistake]) -> dict[str, dict]:
    """
    Counts and estimated cost per mistake code, worst first.

    `cost_r` is only meaningful for the ones where the record says what was left
    on the table — a missing target has no measurable cost, a 1.8R excursion
    closed at −1R has a very precise one.
    """
    grouped: dict[str, dict] = {}

    for mistake in found:
        bucket = grouped.setdefault(
            mistake.code,
            {
                'code': mistake.code,
                'label': TYPES[mistake.code].label if mistake.code in TYPES else mistake.code,
                'count': 0,
                'cost_r': 0.0,
                'trades': [],
                'symbols': {},
            },
        )
        bucket['count'] += 1
        bucket['trades'].append(mistake.trade_id)
        if mistake.cost_r:
            bucket['cost_r'] = round(bucket['cost_r'] + mistake.cost_r, 3)
        if mistake.symbol:
            bucket['symbols'][mistake.symbol] = bucket['symbols'].get(mistake.symbol, 0) + 1

    return dict(
        sorted(grouped.items(), key=lambda item: (-item[1]['cost_r'], -item[1]['count']))
    )


def trades_with(found: list[Mistake], code: str) -> set[str]:
    """Ids of the trades a given detector fired on."""
    return {m.trade_id for m in found if m.code == code}
