"""
The arithmetic of a track record.

Every figure here is in R — profit divided by the risk taken to get it — for the
reason set out in models.Trade: currency measures the account, R measures the
decision.

Nothing in this module knows what a trade is. It takes lists of numbers, so it
can be tested against hand-worked examples and reused for cohorts, strategies
and rules alike.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from statistics import fmean, pstdev, stdev


def _round(value: float | None, places: int = 3) -> float | None:
    return None if value is None else round(value, places)



@dataclass
class Summary:
    """What a set of trades adds up to."""

    n: int
    expectancy: float | None
    total_r: float
    win_rate: float | None
    wins: int
    losses: int
    avg_win: float | None
    avg_loss: float | None
    profit_factor: float | None
    std_dev: float | None
    std_error: float | None
    t_stat: float | None
    max_drawdown_r: float
    best: float | None
    worst: float | None
    longest_loss_streak: int

    def to_dict(self) -> dict:
        return asdict(self)


def summarise(r_multiples: list[float]) -> Summary:
    """Reduce a list of R-multiples to the numbers worth arguing about."""
    values = [float(r) for r in r_multiples]
    n = len(values)

    if n == 0:
        return Summary(
            n=0, expectancy=None, total_r=0.0, win_rate=None, wins=0, losses=0,
            avg_win=None, avg_loss=None, profit_factor=None, std_dev=None,
            std_error=None, t_stat=None, max_drawdown_r=0.0, best=None,
            worst=None, longest_loss_streak=0,
        )

    wins = [v for v in values if v > 0]
    losses = [v for v in values if v <= 0]

    expectancy = fmean(values)
    deviation = stdev(values) if n > 1 else 0.0
    std_error = deviation / math.sqrt(n) if n > 1 and deviation > 0 else None

    gross_win = sum(wins)
    gross_loss = abs(sum(losses))

    return Summary(
        n=n,
        expectancy=_round(expectancy),
        total_r=round(sum(values), 3),
        win_rate=_round(len(wins) / n * 100, 1),
        wins=len(wins),
        losses=len(losses),
        avg_win=_round(fmean(wins)) if wins else None,
        avg_loss=_round(fmean(losses)) if losses else None,
        # A run with no losses has no profit factor, not an infinite one.
        profit_factor=_round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        std_dev=_round(deviation),
        std_error=_round(std_error),
        t_stat=_round(expectancy / std_error) if std_error else None,
        max_drawdown_r=round(max_drawdown(values), 3),
        best=_round(max(values)),
        worst=_round(min(values)),
        longest_loss_streak=longest_loss_streak(values),
    )


def pool(records: list[dict]) -> Summary:
    """
    Add several track records together into the one they amount to.

    Takes the `Summary.to_dict()` of each run rather than the trades, because
    the run files on disk keep their journals and the boards that need this
    read metadata only — loading a hundred and forty journals to answer "how did
    this strategy do overall" would cost seconds on every page load.

    Everything here is exact given rounded inputs. The mean is total R over
    total trades; the variance is the standard pooled form, which adds each
    run's own spread to the spread *between* the runs:

        s^2 = [ sum (n_i - 1) s_i^2  +  sum n_i (m_i - m)^2 ] / (N - 1)

    Two figures are not poolable and are reported as the worst any single run
    produced rather than silently invented: `max_drawdown_r` and
    `longest_loss_streak` both depend on the order trades arrived in, and there
    is no order that interleaves gold with BTC.
    """
    live = [r for r in records if r and (r.get('n') or 0) > 0]
    if not live:
        return summarise([])

    n = sum(r['n'] for r in live)
    total_r = sum(r.get('total_r') or 0.0 for r in live)
    wins = sum(r.get('wins') or 0 for r in live)
    losses = sum(r.get('losses') or 0 for r in live)
    mean = total_r / n

    # Gross win and gross loss, rebuilt from the averages that were kept.
    gross_win = sum((r.get('avg_win') or 0.0) * (r.get('wins') or 0) for r in live)
    gross_loss = abs(sum((r.get('avg_loss') or 0.0) * (r.get('losses') or 0) for r in live))

    if n > 1:
        spread = 0.0
        for r in live:
            count = r['n']
            deviation = r.get('std_dev') or 0.0
            centre = r.get('expectancy')
            centre = mean if centre is None else centre
            spread += (count - 1) * deviation * deviation + count * (centre - mean) ** 2
        variance = spread / (n - 1)
        deviation = math.sqrt(variance) if variance > 0 else 0.0
    else:
        deviation = 0.0

    std_error = deviation / math.sqrt(n) if n > 1 and deviation > 0 else None

    return Summary(
        n=n,
        expectancy=_round(mean),
        total_r=round(total_r, 3),
        win_rate=_round(wins / n * 100, 1),
        wins=wins,
        losses=losses,
        avg_win=_round(gross_win / wins) if wins else None,
        avg_loss=_round(-gross_loss / losses) if losses else None,
        profit_factor=_round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        std_dev=_round(deviation),
        std_error=_round(std_error),
        t_stat=_round(mean / std_error) if std_error else None,
        max_drawdown_r=round(max(r.get('max_drawdown_r') or 0.0 for r in live), 3),
        best=_round(max((r.get('best') for r in live if r.get('best') is not None), default=None)),
        worst=_round(min((r.get('worst') for r in live if r.get('worst') is not None), default=None)),
        longest_loss_streak=max(r.get('longest_loss_streak') or 0 for r in live),
    )


def max_drawdown(r_multiples: list[float]) -> float:
    """
    Deepest peak-to-trough fall of the running R total, as a positive number.

    Measured on the equity path in order, not on the sorted results — the order
    is the whole point. The same trades in a different sequence can be the
    difference between a drawdown you sit through and one you quit during.
    """
    peak = 0.0
    running = 0.0
    worst = 0.0

    for value in r_multiples:
        running += value
        peak = max(peak, running)
        worst = max(worst, peak - running)

    return worst


def longest_loss_streak(r_multiples: list[float]) -> int:
    """The longest run of consecutive non-winning trades."""
    longest = 0
    current = 0
    for value in r_multiples:
        current = current + 1 if value <= 0 else 0
        longest = max(longest, current)
    return longest


def wilson_interval(successes: int, trials: int, z: float = 1.96) -> tuple[float, float]:
    """
    Confidence interval for a hit rate, the Wilson way.

    The textbook normal-approximation interval falls apart at the sample sizes
    a paper account actually produces — at 4 wins from 5 it happily reports an
    upper bound above 100%. Wilson stays inside [0, 1] and stays honest at n=5,
    which is exactly where these decisions get made.
    """
    if trials <= 0:
        return (0.0, 0.0)

    phat = successes / trials
    denominator = 1 + z * z / trials
    centre = phat + z * z / (2 * trials)
    spread = z * math.sqrt(phat * (1 - phat) / trials + z * z / (4 * trials * trials))

    low = (centre - spread) / denominator
    high = (centre + spread) / denominator
    return (round(max(0.0, low), 4), round(min(1.0, high), 4))


def bootstrap_ci(
    values: list[float],
    rounds: int = 2000,
    confidence: float = 0.95,
    seed: int | None = None,
) -> tuple[float, float] | None:
    """
    Percentile bootstrap interval for the mean.

    R-multiple distributions are not normal — they are chopped off at −1 by the
    stop and have a long right tail — so a t-interval understates the spread.
    Resampling makes no distributional assumption at all.
    """
    import random

    n = len(values)
    if n < 3:
        return None

    rng = random.Random(seed)
    means = []
    for _ in range(rounds):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(fmean(sample))

    means.sort()
    tail = (1 - confidence) / 2
    low = means[int(tail * rounds)]
    high = means[min(rounds - 1, int((1 - tail) * rounds))]
    return (round(low, 3), round(high, 3))


def expectancy_delta(cohort: list[float], rest: list[float]) -> float:
    """
    How much better the cohort did, in R per trade.

    Positive means the cohort outperformed. Both sides empty-safe: comparing
    against nothing yields a delta of zero rather than an exception, because a
    cohort that is the entire record is a real state the caller hits on the
    first few cycles.
    """
    if not cohort or not rest:
        return 0.0
    return round(fmean(cohort) - fmean(rest), 4)


def describe_edge(summary: Summary) -> str:
    """
    One line of plain language for the verdict.

    Deliberately reluctant. The failure mode of an automated coach is telling
    you that you have an edge, and the sample size at which that becomes
    defensible is larger than almost anyone waits for.
    """
    if summary.n == 0:
        return 'No closed trades yet.'
    if summary.n < 20:
        return (
            f'{summary.n} trades — too few to judge. Expectancy of '
            f'{summary.expectancy}R here is a description of what happened, not a prediction.'
        )
    if summary.expectancy is None:
        return f'{summary.n} trades, expectancy unavailable.'

    # Losing is called out before any significance test. A system that loses on
    # every trade has a standard error of zero and therefore no t-statistic at
    # all, and "no t-statistic" must never read as "no verdict" — that is the
    # one case where the answer is most obvious.
    if summary.expectancy <= 0:
        return (
            f'{summary.n} trades at {summary.expectancy}R per trade. This is losing money, '
            f'and more of the same will lose more of it.'
        )
    if summary.t_stat is None:
        return f'{summary.n} trades at +{summary.expectancy}R, every one identical — check the data.'
    if summary.t_stat < 2:
        return (
            f'{summary.n} trades at +{summary.expectancy}R, t={summary.t_stat}. Positive, '
            f'but not yet distinguishable from luck.'
        )
    return (
        f'{summary.n} trades at +{summary.expectancy}R, t={summary.t_stat}. '
        f'Holding up so far.'
    )
