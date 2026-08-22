"""
Proving that `indicators.py` still agrees with market.js.

The backtester's whole claim is that it measures the system that will actually
trade. That claim rests on one thing: the Python RSI and the JavaScript RSI
returning the same number. If they ever drift — someone tunes a smoothing
constant on one side, or fixes an off-by-one in a warm-up — every study run
afterwards is measuring a system that does not exist, and nothing about the
output will look wrong.

So it is checked rather than assumed, against real cached candles, at several
prefix lengths. Prefixes matter: an indicator can agree at the end of a long
series and still disagree during its warm-up, and a backtest trades the whole
series including the early part.

The JavaScript side runs through `node`, reading the same cached candle file the
backtest reads. If node is not installed the check reports that it could not
run, which is different from passing and is reported differently.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import candles as candles_mod
from .indicators import Indicators


#: Agreement to floating-point noise. The sliding-window SMA here and the
#: re-summed one in market.js accumulate rounding differently, which shows up
#: around 1e-15; anything above this is a real formula difference.
TOLERANCE = 1e-9

FIELDS = (
    'ema20', 'sma50', 'rsi14', 'atr14', 'adx14', 'pdi', 'mdi',
    # Added with the dials: macd, bollinger and stochastic each back a
    # dial now, so a drift between the two implementations would move a
    # needle rather than only a backtest.
    'macd', 'macdSignal', 'bbUpper', 'bbLower', 'stochK', 'stochD',
)

#: A small script rather than a file in the repo: it exists only for this check,
#: and a stray harness in the project root is one more thing to wonder about.
HARNESS = r'''
const fs = require('fs');
const { __indicators: I } = require(process.argv[2]);
const record = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const candles = record.candles;
const out = [];
for (const i of JSON.parse(process.argv[4])) {
  const slice = candles.slice(0, i + 1);
  const closes = slice.map((c) => c.close);
  const a = I.adx(slice);
  const m = I.macd(closes);
  const b = I.bollinger(closes);
  const s = I.stochastic(slice);
  out.push({
    i,
    ema20: I.ema(closes, 20) ?? null,
    sma50: I.sma(closes, 50) ?? null,
    rsi14: I.rsi(closes, 14) ?? null,
    atr14: I.atr(slice, 14) ?? null,
    adx14: a ? a.adx : null,
    pdi: a ? a.plusDi : null,
    mdi: a ? a.minusDi : null,
    macd: m ? m.macd : null,
    macdSignal: m ? m.signal : null,
    bbUpper: b ? b.upper : null,
    bbLower: b ? b.lower : null,
    stochK: s ? s.k : null,
    stochD: s ? s.d : null,
  });
}
console.log(JSON.stringify(out));
'''


def _pick_series() -> tuple[str, str] | None:
    """Any downloaded series with enough bars to warm every indicator."""
    for row in candles_mod.library():
        if row.get('count', 0) >= 300:
            return row['symbol'], row['interval']
    return None


def check(symbol: str = '', interval: str = '') -> dict:
    """Run both implementations over the same candles and compare."""
    root = Path(__file__).resolve().parent.parent

    node = shutil.which('node')
    if not node:
        return {'ran': False, 'ok': False, 'error': 'node is not on PATH', 'fields': []}

    if not symbol:
        picked = _pick_series()
        if not picked:
            return {
                'ran': False,
                'ok': False,
                'error': 'no cached series with 300+ bars — run: python -m brain data BTCUSD D',
                'fields': [],
            }
        symbol, interval = picked

    record = candles_mod.load(symbol, interval)
    if not record:
        return {'ran': False, 'ok': False, 'error': f'no candles cached for {symbol} {interval}', 'fields': []}

    rows = record['candles']
    # Spread the probes across the series so a warm-up disagreement cannot hide
    # behind a converged tail.
    n = len(rows)
    probes = sorted({60, 90, 120, n // 4, n // 2, (3 * n) // 4, n - 1})
    probes = [i for i in probes if 60 <= i < n]

    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / 'parity-harness.js'
        script.write_text(HARNESS, encoding='utf-8')

        completed = subprocess.run(
            [
                node,
                str(script),
                str(root / 'market.js'),
                str(candles_mod.store_path(symbol, interval)),
                json.dumps(probes),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )

    if completed.returncode != 0:
        return {
            'ran': False,
            'ok': False,
            'error': completed.stderr.strip()[:400] or 'the node harness failed',
            'fields': [],
        }

    js = json.loads(completed.stdout)

    ind = Indicators(rows)
    adx14, pdi, mdi = ind.adx(14)
    macd_line, macd_signal, _ = ind.macd()
    bb_upper, _, bb_lower = ind.bollinger()
    stoch_k, stoch_d = ind.stochastic()
    mine = {
        'ema20': ind.ema(20),
        'sma50': ind.sma(50),
        'rsi14': ind.rsi(14),
        'atr14': ind.atr(14),
        'adx14': adx14,
        'pdi': pdi,
        'mdi': mdi,
        'macd': macd_line,
        'macdSignal': macd_signal,
        'bbUpper': bb_upper,
        'bbLower': bb_lower,
        'stochK': stoch_k,
        'stochD': stoch_d,
    }

    fields = []
    compared = 0
    for field in FIELDS:
        worst = 0.0
        for row in js:
            theirs, ours = row[field], mine[field][row['i']]
            if theirs is None and ours is None:
                continue
            if theirs is None or ours is None:
                worst = float('inf')
                continue
            worst = max(worst, abs(theirs - ours) / max(abs(theirs), 1e-9))
            compared += 1
        fields.append({'field': field, 'worst': worst, 'ok': worst < TOLERANCE})

    ok = all(row['ok'] for row in fields)

    return {
        'ran': True,
        'ok': ok,
        'symbol': symbol,
        'interval': interval,
        'probes': probes,
        'comparisons': compared,
        'tolerance': TOLERANCE,
        'fields': fields,
        'summary': (
            f'{compared} comparisons across {len(probes)} prefixes of {symbol} {interval} — '
            + ('every series agrees to floating-point noise.' if ok else 'A SERIES HAS DRIFTED.')
        ),
    }
