"""
The statistical reads — the ones that are arithmetic on returns, not shapes.

`patterns.py` answers "what is on the chart": a gap, a block, a sweep. This
module answers a different kind of question — "is this series trending or
reverting, and is that claim distinguishable from noise" — and the answers are
statistics rather than objects. Keeping them apart matters because they fail
differently: a pattern is either there or it is not, while a statistic is
always there and is often meaningless, and the honest thing is to say which.

So every function here returns the estimate **and** a measure of whether it is
worth anything — an R², a t-statistic, a sample size. A slope with no R² is a
number that always exists and always has a sign, which is exactly the sort of
thing a model will narrate as a confident call. `ar1` in `patterns.py` already
established the convention with its R² floor; this module follows it.

CAUSALITY, as everywhere: every function takes a bar index `i` and reads
candles `0..i` only.

The windows are ours, in the same sense as `patterns.DISPLACEMENT_ATR` — no
source specifies them, so they are named constants with the reasoning attached
rather than magic numbers buried in a call.
"""

from __future__ import annotations

import math

from .indicators import Indicators


#: Smallest sample any estimator here will work from. Below about thirty
#: returns a t-statistic is describing the window rather than the market.
MIN_SAMPLE = 30

#: R² floor shared by the regression reads, matching patterns.AR1_MIN_R2's
#: reasoning: a signed coefficient explaining nothing is noise with a sign.
MIN_R2 = 0.05

#: Hurst's fair-coin value. Above it a series persists, below it it reverts;
#: the deadband around it is what stops an estimate of 0.503 becoming a call.
HURST_NEUTRAL = 0.5
HURST_DEADBAND = 0.05


def log_returns(ind: Indicators, i: int, window: int) -> list[float]:
    """Log returns over the `window` bars ending at `i`, oldest first."""
    start = max(1, i - window + 1)
    out = []
    for j in range(start, i + 1):
        previous, current = ind.closes[j - 1], ind.closes[j]
        if previous > 0 and current > 0:
            out.append(math.log(current / previous))
    return out


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _stdev(values: list[float]) -> float:
    """Sample standard deviation — these are estimates from a sample, not a population."""
    if len(values) < 2:
        return 0.0
    mean = _mean(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))


def regression(ind: Indicators, i: int, window: int = 60) -> tuple[float, float] | None:
    """
    Least squares fit of close against bar number. Returns (slope per bar, R²).

    The slope is in price units per bar, which is not comparable between a
    5,000-point index and a 1.08 exchange rate — the caller divides by ATR to
    make it a number that means the same thing on any chart.
    """
    start = max(0, i - window + 1)
    ys = ind.closes[start : i + 1]
    n = len(ys)
    if n < MIN_SAMPLE:
        return None

    xs = list(range(n))
    mean_x, mean_y = _mean([float(x) for x in xs]), _mean(ys)

    sxx = sum((x - mean_x) ** 2 for x in xs)
    if sxx <= 0:
        return None

    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / sxx
    intercept = mean_y - slope * mean_x

    residual = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    total = sum((y - mean_y) ** 2 for y in ys)
    r2 = 1 - residual / total if total > 0 else 0.0

    return (slope, r2)


def zscore(ind: Indicators, i: int, window: int = 20) -> float | None:
    """
    How far the close sits from its own recent mean, in standard deviations.

    None where the window has no dispersion at all — a flat series has no
    scale to measure a deviation against, and dividing by it would manufacture
    an enormous reading out of a rounding error.
    """
    start = max(0, i - window + 1)
    values = ind.closes[start : i + 1]
    if len(values) < MIN_SAMPLE // 2:
        return None

    sd = _stdev(values)
    if sd <= 0:
        return None

    return (ind.closes[i] - _mean(values)) / sd


def hurst(ind: Indicators, i: int, window: int = 128) -> float | None:
    """
    The Hurst exponent of log returns, by rescaled range over dyadic blocks.

    0.5 is a random walk. Above it the series persists — a move is more likely
    to be followed by another in the same direction; below it, it reverts.
    R/S is the classical estimator and it is biased on short samples, which is
    why the caller is expected to treat anything inside HURST_DEADBAND of 0.5
    as no reading rather than a weak one.
    """
    returns = log_returns(ind, i, window)
    if len(returns) < 64:
        return None

    points: list[tuple[float, float]] = []
    size = len(returns)

    # Block sizes 8, 16, 32 … up to half the sample, so every size has at
    # least two blocks to average over.
    block = 8
    while block <= size // 2:
        rescaled = []
        for start in range(0, size - block + 1, block):
            chunk = returns[start : start + block]
            mean = _mean(chunk)
            deviations = []
            running = 0.0
            for value in chunk:
                running += value - mean
                deviations.append(running)
            spread = max(deviations) - min(deviations)
            sd = _stdev(chunk)
            if sd > 0 and spread > 0:
                rescaled.append(spread / sd)
        if rescaled:
            points.append((math.log(block), math.log(_mean(rescaled))))
        block *= 2

    if len(points) < 3:
        return None

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    mean_x, mean_y = _mean(xs), _mean(ys)
    sxx = sum((x - mean_x) ** 2 for x in xs)
    if sxx <= 0:
        return None

    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / sxx


def efficiency_ratio(ind: Indicators, i: int, window: int = 20) -> float | None:
    """
    Kaufman's efficiency ratio: net travel divided by total travel, signed.

    +1 is a straight line up, -1 a straight line down, and 0 is a series that
    went nowhere by a long route. The sign carries the direction and the
    magnitude carries how little of the movement was noise, which is exactly
    the pair a dial wants: which way, and how much to believe it.
    """
    start = max(1, i - window + 1)
    if i - start + 1 < 10:
        return None

    net = ind.closes[i] - ind.closes[start - 1]
    path = sum(abs(ind.closes[j] - ind.closes[j - 1]) for j in range(start, i + 1))
    if path <= 0:
        return None

    return net / path


def drift_t(ind: Indicators, i: int, window: int = 60) -> float | None:
    """
    t-statistic of the mean log return: is the drift distinguishable from zero?

    A mean return is always non-zero and always has a sign. The t-statistic is
    what says whether that sign survived the volatility around it, and it is
    the difference between "this market is going up" and "this market moved".
    """
    returns = log_returns(ind, i, window)
    if len(returns) < MIN_SAMPLE:
        return None

    sd = _stdev(returns)
    if sd <= 0:
        return None

    return _mean(returns) / (sd / math.sqrt(len(returns)))


def runs_z(ind: Indicators, i: int, window: int = 60) -> float | None:
    """
    Wald–Wolfowitz runs test on the sign of returns, as a z-score.

    Counts how many times the series changed direction and compares that with
    how many changes a coin would have produced. Strongly negative means fewer
    runs than chance — moves clump, the series trends. Strongly positive means
    more — it alternates, and it is reverting.

    This is deliberately a different question from `ar1`: that one measures the
    size of the dependence, this one measures the *sign pattern* alone and so
    survives a couple of outsized bars that would dominate a least squares fit.
    """
    returns = log_returns(ind, i, window)
    signs = [1 if r > 0 else -1 for r in returns if r != 0]
    n = len(signs)
    if n < MIN_SAMPLE:
        return None

    ups = sum(1 for s in signs if s > 0)
    downs = n - ups
    if ups == 0 or downs == 0:
        return None

    runs = 1 + sum(1 for j in range(1, n) if signs[j] != signs[j - 1])

    expected = 2 * ups * downs / n + 1
    variance = (2 * ups * downs * (2 * ups * downs - n)) / (n * n * (n - 1))
    if variance <= 0:
        return None

    return (runs - expected) / math.sqrt(variance)
