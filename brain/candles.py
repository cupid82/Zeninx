"""
Historical candles — the thing the brain has never had enough of.

The live app fetches 200 bars because that is what a 200-period EMA needs to be
meaningful. That is the right number for reading a chart and the wrong number by
three orders of magnitude for learning anything: a rule needs eight trades in a
cohort before it is even tested, and a paper account trading a few times a day
takes months to produce that. This module is how the record stops being the
bottleneck — it downloads years of bars once, caches them on disk, and lets
`backtest.py` replay them in seconds.

Sources are the same two the Node app already trusts, chosen the same way, and
the difference between them is worth knowing before planning a study:

    Binance    crypto only, but complete — every bar back to the listing, at
               any interval, free and unauthenticated. A 15m BTCUSD study from
               2019 is about 250,000 candles and takes a minute to pull. This
               is where the volume comes from.

    Yahoo      everything else: metals via COMEX futures, FX, stocks, indices.
               Daily bars go back decades. Intraday does NOT — Yahoo serves
               roughly 60 days of 15m and 7 days of 1m, and no amount of asking
               changes it. So an intraday study on gold is a few hundred bars,
               not a few hundred thousand, and `coverage()` says so plainly
               rather than letting a thin sample look like a real one.

Symbol routing mirrors market.js deliberately, including the metals proxy: there
is no spot XAUUSD series anywhere free, so gold candles are COMEX futures, which
carry a basis of a few dollars over spot. Structure and levels are right;
absolute prices sit slightly high. A backtest is a study of structure, so this
is acceptable — but it is recorded on the file rather than left to be
rediscovered later.

Everything here is the standard library. The Node app has no dependencies and
neither does its brain; a learning system that needs a package index to start is
one more thing to be broken on the morning you want to use it.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import config, store
from .jsonstore import read_json


UA = 'Mozilla/5.0 (charts-qwen)'
TIMEOUT = 20

#: Binance caps a klines response at 1000 rows. Paging is what turns that into
#: a decade.
PAGE = 1000

#: Politeness between pages. Binance allows far more than this; the limit is
#: not the constraint, being a good citizen of a free endpoint is.
PAGE_PAUSE_S = 0.15


#: Interval codes, matching market.js so a study and the live chart mean the
#: same thing by "15". `minutes` is what turns a bar count into a date range.
#: `yahoo_days` is how far back Yahoo will serve that interval, and asking for
#: more is not merely pointless — it is a 422. This used to be documented as
#: "Yahoo silently truncates", which was true once and is not any more, and the
#: difference between truncating and refusing is the difference between a short
#: series and no series at all.
#:
#: Binance has no such limit and ignores the field: it serves every bar back to
#: listing, which is why the crypto charts carry two years of 5-minute candles
#: and gold carries two months.
INTERVALS = {
    '1': {'label': '1m', 'binance': '1m', 'yahoo': '1m', 'minutes': 1, 'yahoo_days': 7},
    '5': {'label': '5m', 'binance': '5m', 'yahoo': '5m', 'minutes': 5, 'yahoo_days': 60},
    '15': {'label': '15m', 'binance': '15m', 'yahoo': '15m', 'minutes': 15, 'yahoo_days': 60},
    '30': {'label': '30m', 'binance': '30m', 'yahoo': '30m', 'minutes': 30, 'yahoo_days': 60},
    '60': {'label': '1h', 'binance': '1h', 'yahoo': '60m', 'minutes': 60, 'yahoo_days': 730},
    # Yahoo has no 4h bar. Fetch 1h and fold, exactly as market.js does.
    '240': {'label': '4h', 'binance': '4h', 'yahoo': '60m', 'minutes': 240, 'fold_from': 4,
            'yahoo_days': 730},
    'D': {'label': '1D', 'binance': '1d', 'yahoo': '1d', 'minutes': 1440},
    'W': {'label': '1W', 'binance': '1w', 'yahoo': '1wk', 'minutes': 10080},
}


#: The charts Resources mode offers, and nothing else.
#:
#: A short fixed list rather than "whatever happens to be downloaded". The board
#: answers "how did my strategies do on *this* chart", so the chart has to be
#: something you choose deliberately — and a picker with everything anyone ever
#: downloaded in it is how you end up reading a verdict about a series you
#: forgot you had.
#:
#: Two crypto pairs from Binance, which serve complete history, and three from
#: Yahoo, which does not: see WATCH_INTERVALS.
WATCHLIST = ['BTCUSD', 'ETHUSD', 'XAUUSD', 'EURUSD', 'GBPUSD']

#: …and the timeframes offered for them. Five and fifteen minutes is where every
#: strategy in the vault is actually written to be traded; the daily bars that
#: used to be here produced ten-trade samples that no verdict can be taken from.
#:
#: The honest caveat, which the page repeats: Binance serves years of intraday
#: history, and Yahoo caps it at roughly 60 days no matter what is asked for. So
#: BTCUSD and ETHUSD get two years of 5m bars and gold and the forex pairs get
#: two months. That is a real difference in how much a verdict is worth, not a
#: cosmetic one.
WATCH_INTERVALS = ['5', '15']


def watchlist() -> list[dict]:
    """Every chart and timeframe the mode offers, whether downloaded or not."""
    return [
        {
            'symbol': symbol,
            'interval': interval,
            'label': INTERVALS[interval]['label'],
            'source': route(symbol)['source'],
        }
        for symbol in WATCHLIST
        for interval in WATCH_INTERVALS
    ]


def interval_spec(interval: str) -> dict:
    key = str(interval).upper()
    return INTERVALS.get(key) or INTERVALS.get(str(interval)) or INTERVALS['15']


#: Metals have no free spot series. Same futures contracts market.js proxies to.
METAL_FUTURES = {'XAU': 'GC=F', 'XAG': 'SI=F'}

FIAT = {
    'USD', 'EUR', 'GBP', 'JPY', 'INR', 'CNH', 'CNY', 'AUD', 'CAD', 'CHF', 'NZD',
    'HKD', 'SGD', 'SEK', 'NOK', 'DKK', 'MXN', 'ZAR', 'TRY', 'BRL', 'KRW',
}


class DataError(Exception):
    """A download failed in a way worth telling the user about."""


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


def normalise(symbol: str) -> str:
    """`CRYPTO:BTCUSD` -> `BTCUSD`. The journal stores the bare form."""
    return str(symbol or '').split(':')[-1].upper().strip()


def route(symbol: str) -> dict:
    """
    Where this symbol's candles come from.

    Shape-based, like prices.js: a pair ending in USD whose base is not a metal
    and not a fiat is crypto; a pair of two fiats is FX; a metal is its futures
    contract; anything else is a Yahoo ticker as written.
    """
    bare = normalise(symbol)

    base, quote = bare[:-3], bare[-3:]

    if base in METAL_FUTURES and quote == 'USD':
        return {
            'source': 'yahoo',
            'ticker': METAL_FUTURES[base],
            'symbol': bare,
            'proxy': f'COMEX {"gold" if base == "XAU" else "silver"} futures — carries a basis over spot',
        }

    if base in FIAT and quote in FIAT:
        return {'source': 'yahoo', 'ticker': f'{bare}=X', 'symbol': bare, 'proxy': ''}

    if quote in ('USD', 'USDT') and base and base not in FIAT:
        # Binance quotes crypto against the stablecoin, not the dollar.
        return {'source': 'binance', 'ticker': f'{base}USDT', 'symbol': bare, 'proxy': ''}

    return {'source': 'yahoo', 'ticker': bare, 'symbol': bare, 'proxy': ''}


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def _get_json(url: str):
    request = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        raise DataError(f'{urllib.parse.urlparse(url).netloc} returned {err.code}') from err
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
        raise DataError(f'could not reach {urllib.parse.urlparse(url).netloc}: {err}') from err


def _from_binance(ticker: str, spec: dict, start_ms: int, progress=None) -> list[dict]:
    """
    Page forward from `start_ms` to now.

    Forward rather than backward because Binance returns the *earliest* rows in
    a window: paging forward from the start means each request is full, whereas
    walking back from now re-reads the same tail repeatedly.
    """
    out: list[dict] = []
    cursor = start_ms
    now_ms = int(time.time() * 1000)

    while cursor < now_ms:
        url = (
            'https://api.binance.com/api/v3/klines'
            f'?symbol={ticker}&interval={spec["binance"]}&startTime={cursor}&limit={PAGE}'
        )
        rows = _get_json(url)
        if not rows:
            break

        for k in rows:
            out.append(
                {
                    'time': int(k[0]),
                    'open': float(k[1]),
                    'high': float(k[2]),
                    'low': float(k[3]),
                    'close': float(k[4]),
                    'volume': float(k[5]),
                }
            )

        # Advance past the last bar's open. A short page means we have caught up
        # to the present and there is nothing further to ask for.
        cursor = int(rows[-1][0]) + spec['minutes'] * 60_000
        if progress:
            progress(len(out))
        if len(rows) < PAGE:
            break

        time.sleep(PAGE_PAUSE_S)

    return out


def _from_yahoo(ticker: str, spec: dict, start_ms: int) -> list[dict]:
    """
    One request, for a window Yahoo will actually serve.

    The start is clamped to `yahoo_days` for the interval. Asking for two years
    of 5-minute bars returns HTTP 422 — not a short series, no series — and a
    caller that asked for two years of gold would otherwise get an error rather
    than the sixty days that were always the real answer.

    `coverage()` still reports what arrived rather than what was asked for,
    because the clamp is an upper bound and a thin ticker can return less.
    """
    if spec.get('yahoo_days'):
        earliest = int((time.time() - spec['yahoo_days'] * 86400) * 1000)
        start_ms = max(start_ms, earliest)

    url = (
        f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}'
        f'?interval={spec["yahoo"]}&period1={start_ms // 1000}&period2={int(time.time())}'
    )

    result = (_get_json(url).get('chart') or {}).get('result')
    if not result:
        raise DataError(f'yahoo has no series for {ticker}')

    stamps = result[0].get('timestamp') or []
    quote = ((result[0].get('indicators') or {}).get('quote') or [{}])[0]
    if not stamps:
        raise DataError(f'yahoo returned an empty series for {ticker}')

    out = []
    for i, stamp in enumerate(stamps):
        # Yahoo pads with nulls where the market was closed.
        if quote.get('close', [None])[i] is None or quote.get('open', [None])[i] is None:
            continue
        out.append(
            {
                'time': int(stamp) * 1000,
                'open': float(quote['open'][i]),
                'high': float(quote['high'][i]),
                'low': float(quote['low'][i]),
                'close': float(quote['close'][i]),
                'volume': float((quote.get('volume') or [0])[i] or 0),
            }
        )

    if not out:
        raise DataError(f'yahoo returned only empty bars for {ticker}')
    return out


def fold(rows: list[dict], n: int) -> list[dict]:
    """Fold n consecutive candles into one — 4h out of 1h, same as market.js."""
    out = []
    for i in range(len(rows) % n, len(rows), n):
        group = rows[i : i + n]
        if len(group) < n:
            break
        out.append(
            {
                'time': group[0]['time'],
                'open': group[0]['open'],
                'high': max(c['high'] for c in group),
                'low': min(c['low'] for c in group),
                'close': group[-1]['close'],
                'volume': sum(c['volume'] for c in group),
            }
        )
    return out


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------


def store_dir() -> Path:
    return config.PATHS.brain_dir / 'candles'


def store_path(symbol: str, interval: str) -> Path:
    return store_dir() / f'{normalise(symbol)}_{str(interval).upper()}.json'


def download(symbol: str, interval: str = '15', years: float = 3.0, progress=None) -> dict:
    """
    Fetch and cache. Returns the stored record.

    `years` is a request, not a promise. Yahoo caps intraday history per
    interval and the request is clamped to what it will serve — sixty days for
    5m and 15m — so asking for two years of gold returns two months rather than
    failing. What actually arrived is on the record.
    """
    spec = interval_spec(interval)
    where = route(symbol)

    start_ms = int((time.time() - years * 365.25 * 86400) * 1000)

    if where['source'] == 'binance':
        rows = _from_binance(where['ticker'], spec, start_ms, progress=progress)
    else:
        rows = _from_yahoo(where['ticker'], spec, start_ms)

    if spec.get('fold_from') and where['source'] != 'binance':
        rows = fold(rows, spec['fold_from'])

    # Ascending, unique by open time. A page boundary can repeat a bar and a
    # duplicated candle is a duplicated signal.
    seen: dict[int, dict] = {}
    for row in rows:
        seen[row['time']] = row
    rows = [seen[t] for t in sorted(seen)]

    if not rows:
        raise DataError(f'no candles came back for {symbol} {interval}')

    record = {
        'version': 1,
        'symbol': where['symbol'],
        'interval': str(interval).upper(),
        'label': spec['label'],
        'source': where['source'],
        'ticker': where['ticker'],
        'proxy': where['proxy'],
        'downloaded_at': datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z'),
        'count': len(rows),
        'first': rows[0]['time'],
        'last': rows[-1]['time'],
        'candles': rows,
    }

    record['backend'] = store.save_series(record)
    return record


def load(symbol: str, interval: str = '15') -> dict | None:
    """The cached record, or None if this pair has never been downloaded."""
    return store.load_series(symbol, interval)


def candles(symbol: str, interval: str = '15') -> list[dict]:
    record = load(symbol, interval)
    return list(record.get('candles') or []) if record else []


def _summarise(record: dict, fallback_name: str = '') -> dict:
    """One library row. Deliberately never touches `candles` — see library()."""
    return {
        'symbol': record.get('symbol', fallback_name),
        'interval': record.get('interval', '?'),
        'label': record.get('label', ''),
        'source': record.get('source', ''),
        'proxy': record.get('proxy', ''),
        'count': record.get('count', 0),
        'downloaded_at': record.get('downloaded_at', ''),
        **coverage(record),
    }


def library() -> list[dict]:
    """
    Everything in the store, without loading the candle arrays.

    On Mongo the metadata is a separate collection, so this is one query over a
    handful of small documents rather than a walk that deserialises 70,000 bars
    per series only to throw them away.
    """
    rows = store.list_series()
    if rows is not None:
        return [_summarise(record) for record in rows]

    folder = store_dir()
    if not folder.exists():
        return []

    out = []
    for path in sorted(folder.glob('*.json')):
        record = read_json(path, default=None)
        if not record:
            continue
        out.append(_summarise(record, fallback_name=path.stem))
    return out


def coverage(record: dict) -> dict:
    """
    What the download actually covers, in plain language.

    This exists because "3 years of gold 15m" and "58 days of gold 15m" produce
    studies that look identical in every other respect, and only one of them is
    worth believing.
    """
    # `first`, `last` and `count` are on every record the downloader writes, so
    # this works on a metadata-only row from the Mongo library — where pulling
    # the bars back just to read their end stamps would defeat the point of
    # keeping them in a separate collection.
    rows = record.get('candles') or []
    first = record.get('first')
    last = record.get('last')
    total = record.get('count') or len(rows)

    if first is None or last is None:
        if not rows:
            return {'days': 0, 'from': '', 'to': '', 'note': 'empty'}
        first, last = rows[0]['time'], rows[-1]['time']

    if not total:
        return {'days': 0, 'from': '', 'to': '', 'note': 'empty'}

    days = (last - first) / 86_400_000

    def stamp(ms: int) -> str:
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime('%Y-%m-%d')

    spec = interval_spec(record.get('interval', '15'))
    expected = (days * 1440) / spec['minutes'] if spec['minutes'] else 0
    # Weekends and holidays make a Yahoo series legitimately sparse; a crypto
    # series that is sparse means bars are genuinely missing.
    density = total / expected if expected else 1.0

    note = ''
    if record.get('source') == 'yahoo' and spec['minutes'] < 1440 and days < 90:
        note = 'Yahoo caps intraday history — this is all it will serve'
    elif density < 0.5 and record.get('source') == 'binance':
        note = 'gaps in the series'

    return {
        'days': round(days, 1),
        'from': stamp(first),
        'to': stamp(last),
        'note': note,
    }
