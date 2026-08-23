"""
Where candles live — Atlas if it is configured, disk if it is not.

The rest of the brain does not know or care which. `candles.py` calls
`save_series`, `load_series` and `list_series` and gets the same record shape
back either way, so a machine with no `MONGODB_URI` behaves exactly as it did
before this module existed. That fallback is deliberate: the package docstring
in `candles.py` promises the brain starts with nothing but the standard
library, and a learning system that cannot boot because a package index was
down is one more thing broken on the morning you wanted it.

WHY MONGO AT ALL. Two years of 15m BTCUSD is 70,128 bars and 12MB of
pretty-printed JSON on disk. Five series is 23MB, and the forex intraday this
project wants would take that past 100MB — all of it sitting on one laptop,
all of it re-downloaded on any other machine. Atlas holds it once.

HOW IT IS STORED. Not one document per bar. A bar as its own document costs
roughly 130 bytes once BSON overhead and the index entry are counted, and
740,000 of them would be ~125MB against a 512MB free tier — a quarter of the
budget spent on repeating the words "open", "high", "low" and "close" 740,000
times.

Instead each month of one series is a single document holding six parallel
arrays:

    {_id: "BTCUSD_15_2024-08", symbol, interval, month,
     t: [...], o: [...], h: [...], l: [...], c: [...], v: [...]}

The field names are paid for once per month rather than once per bar, which
puts those same 740,000 bars near 35MB before Atlas applies its own
compression. Reading a series is one indexed query returning a few dozen
documents, and re-downloading replaces whole months rather than diffing bars.

Months are the bucket because they divide the work the way a download does. A
month of 1m bars is ~43,000 values per array, comfortably inside the 16MB
document ceiling; a year of them would not be.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from . import config
from .jsonstore import read_json, write_json


#: Set MONGODB_URI in .env to move the store to Atlas. Absent, everything below
#: falls through to the disk paths this module replaced.
URI = os.environ.get('MONGODB_URI', '').strip()
DB_NAME = os.environ.get('MONGODB_DB', 'zenin').strip() or 'zenin'

META = 'candle_meta'   # one document per series, no bars
BARS = 'candle_bars'   # one document per series-month, six parallel arrays

_client = None
_failed = ''


class StoreError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# connection
# ---------------------------------------------------------------------------


def configured() -> bool:
    return bool(URI)


def _connect():
    """
    The live client, or None if Mongo is not usable.

    Never raises. A store that cannot reach Atlas falls back to disk rather
    than taking the whole brain down with it — the same reasoning `brain.js`
    applies to a slow brief, where a timeout is treated as "no brief" and not
    as a problem to report.
    """
    global _client, _failed

    if not URI:
        return None
    if _client is not None:
        return _client
    if _failed:
        return None

    try:
        from pymongo import MongoClient
    except ImportError:
        _failed = 'pymongo is not installed - run: python -m pip install "pymongo[srv]"'
        return None

    try:
        client = MongoClient(URI, serverSelectionTimeoutMS=8000, appname='zenin-brain')
        client.admin.command('ping')
    except Exception as err:  # noqa: BLE001 - any failure means "use disk"
        _failed = f'{type(err).__name__}: {err}'
        return None

    _ensure_indexes(client[DB_NAME])
    _client = client
    return _client


def _ensure_indexes(db) -> None:
    """
    Idempotent, and cheap after the first call.

    `series` on the bar buckets is the only index that matters: every read is
    "give me every month of this symbol at this interval", and without it that
    is a collection scan.
    """
    db[BARS].create_index('series')
    db[META].create_index('symbol')


def status() -> dict:
    """What Resources mode shows in its header."""
    if not URI:
        return {
            'backend': 'disk',
            'ok': True,
            'detail': 'MONGODB_URI is not set - candles are on disk',
        }

    client = _connect()
    if client is None:
        return {'backend': 'disk', 'ok': False, 'detail': _failed}

    try:
        stats = client[DB_NAME].command('dbStats')
        used = stats.get('dataSize', 0) + stats.get('indexSize', 0)
        return {
            'backend': 'mongo',
            'ok': True,
            'db': DB_NAME,
            'bytes': used,
            'detail': f'{used / 1_048_576:.1f} MB used in {DB_NAME}',
        }
    except Exception as err:  # noqa: BLE001
        return {'backend': 'mongo', 'ok': False, 'detail': str(err)}


# ---------------------------------------------------------------------------
# bucketing
# ---------------------------------------------------------------------------


def key(symbol: str, interval: str) -> str:
    return f'{str(symbol).upper()}_{str(interval).upper()}'


def _month_of(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime('%Y-%m')


def _to_buckets(series: str, symbol: str, interval: str, rows: list[dict]) -> list[dict]:
    """Split ascending bars into one document per calendar month."""
    months: dict[str, list[dict]] = {}
    for row in rows:
        months.setdefault(_month_of(row['time']), []).append(row)

    out = []
    for month, bars in sorted(months.items()):
        out.append(
            {
                '_id': f'{series}_{month}',
                'series': series,
                'symbol': symbol,
                'interval': interval,
                'month': month,
                'n': len(bars),
                't': [int(b['time']) for b in bars],
                'o': [float(b['open']) for b in bars],
                'h': [float(b['high']) for b in bars],
                'l': [float(b['low']) for b in bars],
                'c': [float(b['close']) for b in bars],
                'v': [float(b.get('volume') or 0) for b in bars],
            }
        )
    return out


def _from_buckets(docs: list[dict]) -> list[dict]:
    """Parallel arrays back into the dict-per-bar shape the engine reads."""
    rows = []
    for doc in sorted(docs, key=lambda d: d.get('month', '')):
        times = doc.get('t') or []
        opens = doc.get('o') or []
        highs = doc.get('h') or []
        lows = doc.get('l') or []
        closes = doc.get('c') or []
        vols = doc.get('v') or []
        for i in range(len(times)):
            rows.append(
                {
                    'time': times[i],
                    'open': opens[i],
                    'high': highs[i],
                    'low': lows[i],
                    'close': closes[i],
                    'volume': vols[i] if i < len(vols) else 0,
                }
            )
    rows.sort(key=lambda r: r['time'])
    return rows


# ---------------------------------------------------------------------------
# the interface candles.py uses
# ---------------------------------------------------------------------------


def _disk_path(symbol: str, interval: str):
    return config.PATHS.brain_dir / 'candles' / f'{key(symbol, interval)}.json'


def save_series(record: dict) -> str:
    """
    Persist one downloaded record. Returns the backend that took it.

    The bar buckets are replaced wholesale rather than merged. A re-download is
    the user saying "this series is stale", and a month rewritten from the same
    source is the same month.
    """
    symbol, interval = record['symbol'], record['interval']
    series = key(symbol, interval)
    rows = record.get('candles') or []

    client = _connect()
    if client is None:
        write_json(_disk_path(symbol, interval), record)
        return 'disk'

    db = client[DB_NAME]
    meta = {k: v for k, v in record.items() if k != 'candles'}
    meta['_id'] = series
    meta['series'] = series

    db[META].replace_one({'_id': series}, meta, upsert=True)
    db[BARS].delete_many({'series': series})

    buckets = _to_buckets(series, symbol, interval, rows)
    if buckets:
        db[BARS].insert_many(buckets, ordered=False)
    return 'mongo'


def load_series(symbol: str, interval: str = '15') -> dict | None:
    """The full record including candles, or None if never downloaded."""
    series = key(symbol, interval)

    client = _connect()
    if client is None:
        return read_json(_disk_path(symbol, interval), default=None)

    db = client[DB_NAME]
    meta = db[META].find_one({'_id': series})
    if not meta:
        return None

    docs = list(db[BARS].find({'series': series}))
    record = {k: v for k, v in meta.items() if k not in ('_id', 'series')}
    record['candles'] = _from_buckets(docs)
    return record


def list_series() -> list[dict] | None:
    """
    Metadata for every stored series, without pulling a single bar.

    None means "not using Mongo" — `candles.py` then walks the disk folder as
    it always did. An empty list means Mongo is connected and genuinely empty.
    """
    client = _connect()
    if client is None:
        return None

    db = client[DB_NAME]
    return [
        {k: v for k, v in doc.items() if k not in ('_id', 'series')}
        for doc in db[META].find().sort('_id', 1)
    ]


def drop_series(symbol: str, interval: str) -> bool:
    client = _connect()
    if client is None:
        path = _disk_path(symbol, interval)
        if path.exists():
            path.unlink()
            return True
        return False

    series = key(symbol, interval)
    db = client[DB_NAME]
    db[BARS].delete_many({'series': series})
    return db[META].delete_one({'_id': series}).deleted_count > 0
