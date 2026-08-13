"""
Indicators, as causal series.

Two properties define this module, and both are correctness requirements rather
than preferences.

CAUSALITY. Every value at index `i` is computed from candles 0..i and nothing
after. That is not a convention to be careful about — it is the entire
no-look-ahead guarantee, moved from something the strategy author has to
remember into something the data structure makes impossible to get wrong. A
strategy asks for `ind.rsi(14)[i]` and cannot reach tomorrow's close even by
accident, because tomorrow's close did not participate in producing that number.

PARITY WITH market.js. These are the same formulas the live app computes in
JavaScript, seeded and smoothed identically, so a backtest measures the system
that will actually trade. Two implementations of RSI that disagree by a point
produce a study of a system that does not exist — the most expensive kind of
wrong, because it looks completely normal. `brain.tests` checks the two against
each other on real candles rather than trusting that they match.

The series form is also what makes a study finish. market.js computes a scalar
at the last bar, which is right for reading one chart; recomputing that for
every bar of a 250,000-bar replay is quadratic and would take hours. Each series
here is computed once, in one pass, and indexed.

Values are `None` until an indicator has enough history to be meaningful, and
`None` is the honest answer rather than a zero that a comparison would silently
treat as a signal.
"""

from __future__ import annotations


def _wilder(seed: float, values: list[float], period: int) -> list[float]:
    """Wilder's smoothing, `value = (value * (period - 1) + new) / period`."""
    out = [seed]
    for value in values:
        out.append((out[-1] * (period - 1) + value) / period)
    return out


class Indicators:
    """
    Every series for one candle array, computed on demand and cached.

    Built once per backtest run. A strategy that asks for `ema(20)` on all
    50,000 bars pays for it once.
    """

    def __init__(self, candles: list[dict]):
        self.candles = candles
        self.n = len(candles)
        self.opens = [c['open'] for c in candles]
        self.highs = [c['high'] for c in candles]
        self.lows = [c['low'] for c in candles]
        self.closes = [c['close'] for c in candles]
        self._cache: dict[tuple, list] = {}

    def _memo(self, key: tuple, build):
        if key not in self._cache:
            self._cache[key] = build()
        return self._cache[key]

    # -- moving averages ---------------------------------------------------

    def sma(self, period: int, source: list[float] | None = None) -> list[float | None]:
        def build():
            values = source if source is not None else self.closes
            out: list[float | None] = [None] * self.n
            if self.n < period:
                return out
            window = sum(values[:period])
            out[period - 1] = window / period
            for i in range(period, self.n):
                window += values[i] - values[i - period]
                out[i] = window / period
            return out

        return self._memo(('sma', period, id(source)), build)

    def ema(self, period: int) -> list[float | None]:
        """Seeded with the SMA of the first `period` closes, as market.js does."""

        def build():
            out: list[float | None] = [None] * self.n
            if self.n < period:
                return out
            k = 2 / (period + 1)
            out[period - 1] = sum(self.closes[:period]) / period
            for i in range(period, self.n):
                out[i] = self.closes[i] * k + out[i - 1] * (1 - k)
            return out

        return self._memo(('ema', period), build)

    # -- oscillators -------------------------------------------------------

    def rsi(self, period: int = 14) -> list[float | None]:
        def build():
            out: list[float | None] = [None] * self.n
            if self.n < period + 1:
                return out

            gain = loss = 0.0
            for i in range(1, period + 1):
                delta = self.closes[i] - self.closes[i - 1]
                if delta >= 0:
                    gain += delta
                else:
                    loss -= delta
            gain /= period
            loss /= period

            out[period] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)

            for i in range(period + 1, self.n):
                delta = self.closes[i] - self.closes[i - 1]
                gain = (gain * (period - 1) + max(delta, 0)) / period
                loss = (loss * (period - 1) + max(-delta, 0)) / period
                out[i] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)

            return out

        return self._memo(('rsi', period), build)

    # -- range -------------------------------------------------------------

    def true_range(self) -> list[float | None]:
        def build():
            out: list[float | None] = [None] * self.n
            for i in range(1, self.n):
                prev = self.closes[i - 1]
                out[i] = max(
                    self.highs[i] - self.lows[i],
                    abs(self.highs[i] - prev),
                    abs(self.lows[i] - prev),
                )
            return out

        return self._memo(('tr',), build)

    def atr(self, period: int = 14) -> list[float | None]:
        def build():
            out: list[float | None] = [None] * self.n
            tr = self.true_range()
            if self.n < period + 1:
                return out

            value = sum(tr[1 : period + 1]) / period
            out[period] = value
            for i in range(period + 1, self.n):
                value = (value * (period - 1) + tr[i]) / period
                out[i] = value
            return out

        return self._memo(('atr', period), build)

    # -- trend strength ----------------------------------------------------

    def adx(self, period: int = 14) -> tuple[list, list, list]:
        """
        Wilder's ADX with +DI/−DI, as three aligned series.

        The smoothing here is the *sum* form (`value - value/period + new`),
        not the average form used for ATR. They are different recursions and
        market.js uses each in its own place; matching that exactly is what
        keeps the two implementations agreeing to the last decimal.
        """

        def build():
            adx_out: list[float | None] = [None] * self.n
            pdi_out: list[float | None] = [None] * self.n
            mdi_out: list[float | None] = [None] * self.n

            if self.n < period * 2 + 1:
                return adx_out, pdi_out, mdi_out

            plus, minus, tr = [], [], []
            for i in range(1, self.n):
                up = self.highs[i] - self.highs[i - 1]
                down = self.lows[i - 1] - self.lows[i]
                plus.append(up if (up > down and up > 0) else 0.0)
                minus.append(down if (down > up and down > 0) else 0.0)
                prev = self.closes[i - 1]
                tr.append(
                    max(
                        self.highs[i] - self.lows[i],
                        abs(self.highs[i] - prev),
                        abs(self.lows[i] - prev),
                    )
                )

            def smooth(series: list[float]) -> list[float]:
                value = sum(series[:period])
                out = [value]
                for i in range(period, len(series)):
                    value = value - value / period + series[i]
                    out.append(value)
                return out

            tr_s, plus_s, minus_s = smooth(tr), smooth(plus), smooth(minus)

            # Series index j corresponds to candle index j + period.
            dx: list[float] = []
            dx_at: list[int] = []
            for j in range(len(tr_s)):
                candle = j + period
                if not tr_s[j]:
                    continue
                pdi = plus_s[j] / tr_s[j] * 100
                mdi = minus_s[j] / tr_s[j] * 100
                pdi_out[candle] = pdi
                mdi_out[candle] = mdi
                total = pdi + mdi
                dx.append(abs(pdi - mdi) / total * 100 if total else 0.0)
                dx_at.append(candle)

            if len(dx) >= period:
                value = sum(dx[:period]) / period
                adx_out[dx_at[period - 1]] = value
                for j in range(period, len(dx)):
                    value = (value * (period - 1) + dx[j]) / period
                    adx_out[dx_at[j]] = value

            return adx_out, pdi_out, mdi_out

        return self._memo(('adx', period), build)

    # -- channels ----------------------------------------------------------

    def donchian(self, period: int = 20) -> tuple[list, list]:
        """
        Rolling high/low of the `period` bars ENDING AT i, inclusive.

        Inclusive of the current bar, so a breakout system must compare against
        the channel as of the *previous* bar or it will read its own breakout as
        already contained. That is the classic silent look-ahead in a Donchian
        system and the reason this docstring exists.
        """

        def build():
            high_out: list[float | None] = [None] * self.n
            low_out: list[float | None] = [None] * self.n
            for i in range(period - 1, self.n):
                window_high = self.highs[i - period + 1 : i + 1]
                window_low = self.lows[i - period + 1 : i + 1]
                high_out[i] = max(window_high)
                low_out[i] = min(window_low)
            return high_out, low_out

        return self._memo(('donchian', period), build)

    # -- structure ---------------------------------------------------------

    def swing_low(self, i: int, span: int = 3, lookback: int = 40) -> float | None:
        """
        The most recent confirmed swing low at or before bar `i`.

        Confirmation needs `span` bars on each side, so the newest candidate is
        `i - span` — a pivot cannot be known until the bars after it exist.
        Returning the unconfirmed low would be look-ahead of exactly the kind
        that makes a stop look tighter than it could ever have been.
        """
        start = max(span, i - lookback)
        for j in range(i - span, start - 1, -1):
            window = self.lows[j - span : j + span + 1]
            if window and self.lows[j] == min(window):
                return self.lows[j]
        return None

    def swing_high(self, i: int, span: int = 3, lookback: int = 40) -> float | None:
        start = max(span, i - lookback)
        for j in range(i - span, start - 1, -1):
            window = self.highs[j - span : j + span + 1]
            if window and self.highs[j] == max(window):
                return self.highs[j]
        return None
