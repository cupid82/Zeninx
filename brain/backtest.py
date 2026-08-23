"""
The replay engine — history, one bar at a time, with nothing borrowed from the
future.

The paper account produces a handful of trades a week. `describe_edge` needs
eight in a cohort before it will say anything and a permutation test wants many
more than that before it means much, so the honest verdict on a live record this
young is "not proven", and it will stay that way for months. This module is how
the brain gets something to be sure about: the same strategies, replayed over
years of real candles, producing thousands of trades in the exact shape the
journal already speaks.

Four rules make the difference between a study and a fantasy. Each one exists
because breaking it is the standard way backtests come out profitable and live
accounts do not.

    1. THE SIGNAL BAR IS NOT THE ENTRY BAR. A signal read off bar i fills at
       bar i+1's open. You cannot buy at a price that had already printed by the
       time you knew you wanted it.

    2. THE STOP WINS TIES. When one bar's range contains both the stop and the
       target, this engine records a loss. The bar does not say which came
       first, and assuming the good one is how a mediocre system is made to look
       excellent. On the 15m chart this single rule is worth more than every
       other parameter here.

    3. COSTS ARE REAL AND ASYMMETRIC. Entries slip against you. Stop-outs slip
       against you — a stop is a market order once triggered. Targets are limit
       orders and fill at the price or not at all. Commission is charged both
       sides. Set these to zero and any nonsense looks tradeable.

    4. THE SIZE COMES FROM THE STOP. Never the reverse. Risk is a fixed
       fraction of the balance, the stop distance is whatever the chart says,
       and the size is what falls out — the same rule the live model is held to
       and is not allowed to override.

The output is written as a `paper-account.json`-shaped file, which is not a
coincidence: `journal.load_trades(path)` reads it with no changes at all, so
mistakes.py, stats.py, permutation.py and the whole rule lifecycle work on
replayed trades exactly as they work on real ones.

That last property comes with a hazard, and `learn()` at the bottom of this file
is the answer to it: rules learned from a backtest must never be written into
the live rule book. A rule that earned its place across 4,000 replayed trades is
evidence about a *system*, not about the model's own judgement, and quietly
merging the two would mean the model is told it has proven something it has
never actually done. Each run learns into its own directory.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import candles as candles_mod, config, systems as systems_mod
from .indicators import Indicators
from .jsonstore import read_json, write_json
from .models import stable_id, utcnow
from .stats import describe_edge, summarise


#: Cost defaults, in basis points of the traded price. Binance spot taker is
#: 10bp; 5 is a reasonable stand-in for a maker/taker mix and is stated here so
#: it can be argued with rather than discovered later.
COMMISSION_BPS = 5.0
SLIPPAGE_BPS = 2.0

#: …but a basis point is not the same trade in every market, and charging one
#: number everywhere is not conservatism, it is a wrong answer.
#:
#: Costs are a fraction of *price*. Stops are a fraction of *volatility*. When
#: those two are the same order of magnitude the cost model decides the result
#: before the strategy does, and on the charts this app offers they are not
#: remotely comparable:
#:
#:     5-minute candles     ATR / price     smallest allowed stop (0.5 ATR)
#:     ----------------     -----------     -------------------------------
#:     BTCUSD                    12.5 bp                  6.2 bp
#:     ETHUSD                    18.0 bp                  9.0 bp
#:     XAUUSD                    10.8 bp                  5.4 bp
#:     EURUSD                     1.6 bp                  0.8 bp
#:     GBPUSD                     1.7 bp                  0.9 bp
#:
#: Both figures below are charged per leg, so 5bp commission is 10bp on a round
#: trip. Charged against a 0.8bp stop, that is fifteen times the entire risk of
#: the trade — every EURUSD position would open fifteen R underwater, and a
#: replay of it measures the fee schedule rather than the method. That is what
#: produced a 3.5% win rate on the forex charts, and it was not the strategies.
#:
#: EVERY NUMBER HERE IS OURS, and each is a retail estimate rather than a
#: measurement:
#:
#:   crypto  Binance spot taker is 10bp per side, 7.5 with the fee token. 5 is
#:           the optimistic end and is what this repo has always charged, so the
#:           findings already written down stay comparable.
#:   forex   An ECN account pays about $3.50 per $100,000 per side, which is
#:           0.35bp. EURUSD trades at a fifth of a pip in normal hours; on a
#:           1.16 handle a pip is 0.86bp, so half the spread is roughly 0.1-0.2.
#:   metal   Spot gold quotes 20-50 cents wide on a 4,400 handle — 0.5 to 1.1bp
#:           — with commission usually inside the spread rather than beside it.
#:
#: Change one and every verdict on that market changes with it. A study whose
#: conclusion flips on a tenth of a basis point was never about the strategy.
MARKET_COSTS = {
    'crypto': {'commission_bps': 5.0, 'slippage_bps': 2.0},
    'forex': {'commission_bps': 0.35, 'slippage_bps': 0.2},
    'metal': {'commission_bps': 0.5, 'slippage_bps': 0.5},
}


def market_of(symbol: str) -> str:
    """
    Which cost class a symbol trades in: 'crypto', 'forex' or 'metal'.

    Read off `candles.route`, which already decides this to pick a data source —
    so a symbol cannot be crypto for downloading and forex for costing.
    """
    where = candles_mod.route(symbol)
    if where['source'] == 'binance':
        return 'crypto'
    if where['symbol'][:3] in candles_mod.METAL_FUTURES:
        return 'metal'
    return 'forex'


def costs_for(symbol: str) -> dict:
    """The commission and slippage this symbol is charged, in bps per leg."""
    return dict(MARKET_COSTS[market_of(symbol)])

#: Fraction of the balance risked per trade. Matches the live account default.
RISK_PCT = 0.01
STARTING_BALANCE = 2000.0


def _iso(ms: int) -> str:
    return (
        datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace('+00:00', 'Z')
    )


def runs_dir() -> Path:
    return config.PATHS.brain_dir / 'backtests'


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------


def run(
    system_name: str,
    symbol: str,
    interval: str = '15',
    *,
    commission_bps: float | None = None,
    slippage_bps: float | None = None,
    risk_pct: float = RISK_PCT,
    starting_balance: float = STARTING_BALANCE,
    limit: int | None = None,
) -> dict:
    """
    Replay one system over one cached symbol.

    Raises rather than returning an empty study if the candles are not there —
    a backtest of no data is not a result, it is a missing download.
    """
    system = systems_mod.get(system_name)

    record = candles_mod.load(symbol, interval)
    if not record:
        raise FileNotFoundError(
            f'no candles cached for {candles_mod.normalise(symbol)} {interval}. '
            f'Download them first: python -m brain data {symbol} {interval}'
        )

    rows = list(record.get('candles') or [])
    if limit:
        rows = rows[-limit:]

    if len(rows) < system.warmup + 10:
        raise ValueError(
            f'{len(rows)} candles is not enough for {system.name}, which needs at least '
            f'{system.warmup + 10}'
        )

    ind = Indicators(rows)
    label = record.get('label') or candles_mod.interval_spec(interval)['label']
    bare = record.get('symbol') or candles_mod.normalise(symbol)
    costs = _costs(bare, commission_bps, slippage_bps, risk_pct)

    desk = _desk(starting_balance)
    # The last bar can never be an entry bar — there is no i+1 to fill on.
    for i in range(system.warmup, len(rows) - 1):
        _step(desk, system, rows, ind, i, bare, label, costs)

    return _result(system, desk, rows, record, interval, bare, label, costs, starting_balance)


def run_many(
    system_names: list[str],
    symbol: str,
    interval: str = '15',
    *,
    commission_bps: float | None = None,
    slippage_bps: float | None = None,
    risk_pct: float = RISK_PCT,
    starting_balance: float = STARTING_BALANCE,
    limit: int | None = None,
    progress=None,
    stopping=None,
) -> tuple[list[dict], list[dict]] | None:
    """
    Replay many systems over one series in a **single pass**, and return
    (results, skipped).

    Identical arithmetic to calling `run` once per system — each system keeps
    its own balance, its own open position and its own journal, and the bar loop
    below is the same loop — but roughly five times faster, for two reasons that
    are both about doing work once instead of twenty-eight times.

    The indicators are built once. `Indicators` computes EMA, ATR, ADX, the
    pivot lists and the delta series on first ask and caches them; a fresh one
    per system pays for all of that again on the same candles.

    More importantly the *detectors* are shared. Asking every system about the
    same bar before moving on means `sweep(i)`, `structure_shift(i)`,
    `open_gaps(i)`, `vwap_bands(i)` and the volume profile are each computed
    once at bar i and answered from cache twenty-seven more times. Run
    system-by-system instead and every pass recomputes them from scratch, which
    is what made a full check of one 70,000-bar series take nine minutes.

    `stopping()` is checked periodically. A stop mid-pass returns None and
    nothing is saved for this series: a replay that covered 40,000 of 70,128
    bars is not a shorter backtest, it is a wrong one, and saving it would put a
    number on the board that no command reproduces.
    """
    record = candles_mod.load(symbol, interval)
    if not record:
        raise FileNotFoundError(
            f'no candles cached for {candles_mod.normalise(symbol)} {interval}. '
            f'Download them first: python -m brain data {symbol} {interval}'
        )

    rows = list(record.get('candles') or [])
    if limit:
        rows = rows[-limit:]

    label = record.get('label') or candles_mod.interval_spec(interval)['label']
    bare = record.get('symbol') or candles_mod.normalise(symbol)
    costs = _costs(bare, commission_bps, slippage_bps, risk_pct)

    playing, skipped = [], []
    for name in system_names:
        system = systems_mod.get(name)
        if len(rows) < system.warmup + 10:
            # Not a failure — a fact about the data. Reported so the page can
            # say "too short" rather than leaving a silent hole in the board.
            skipped.append({
                'system': name,
                'why': f'{len(rows)} candles is not enough for {name}, '
                       f'which needs at least {system.warmup + 10}',
            })
            continue
        playing.append(system)

    if not playing:
        return ([], skipped)

    ind = Indicators(rows)
    desks = {system.name: _desk(starting_balance) for system in playing}
    last = len(rows) - 1

    for i in range(min(system.warmup for system in playing), last):
        # Once every few hundred bars, not every bar: the check itself is cheap
        # but a function call twenty-eight million times is not.
        if not i % 256:
            if stopping is not None and stopping():
                return None
            if progress is not None:
                progress(i, last)

        for system in playing:
            if i >= system.warmup:
                _step(desks[system.name], system, rows, ind, i, bare, label, costs)

    return (
        [
            _result(system, desks[system.name], rows, record, interval, bare, label,
                    costs, starting_balance)
            for system in playing
        ],
        skipped,
    )


def _costs(symbol: str, commission_bps, slippage_bps, risk_pct: float) -> dict:
    """
    What this replay charges. Explicit arguments win; otherwise the market's own.

    Passing a number means "measure it at this cost" and is how the README's
    zero-cost comparison was produced. Passing nothing means "charge what this
    instrument actually costs", which is the only default that gives the same
    answer on gold as it does on Bitcoin.
    """
    default = costs_for(symbol)
    return {
        'market': market_of(symbol),
        'commission_bps': default['commission_bps'] if commission_bps is None else commission_bps,
        'slippage_bps': default['slippage_bps'] if slippage_bps is None else slippage_bps,
        'risk_pct': risk_pct,
    }


def _desk(starting_balance: float) -> dict:
    """One system's balance, open position and journal during a replay."""
    return {'balance': starting_balance, 'position': None, 'journal': []}


def _step(desk: dict, system, rows: list[dict], ind, i: int,
          symbol: str, timeframe: str, costs: dict) -> None:
    """
    One bar, for one system. The whole of the engine's decision order.

    Extracted so that `run` and `run_many` cannot drift apart. A one-system
    replay and a twenty-eight-system replay disagreeing about the same candles
    would be the worst kind of bug here: both would look completely normal.
    """
    # ---- manage what is open, before looking for anything new --------------
    if desk['position'] is not None:
        closed = _mark(desk['position'], rows[i], costs['slippage_bps'])
        if closed:
            trade, desk['balance'] = _book(
                desk['position'], closed, desk['balance'],
                costs['commission_bps'], symbol, timeframe, system,
            )
            desk['journal'].append(trade)
            desk['position'] = None
        else:
            # One position at a time. No pyramiding, and no second entry while
            # the first is still deciding.
            return

    # ---- look for a new one -------------------------------------------------
    signal = system.signal(ind, i)
    if signal is None:
        return

    opened = _open(
        signal, rows[i + 1], desk['balance'] * costs['risk_pct'], costs['slippage_bps'], i + 1
    )
    if opened is not None:
        desk['position'] = opened


def _result(system, desk: dict, rows: list[dict], record: dict, interval: str,
            symbol: str, timeframe: str, costs: dict, starting_balance: float) -> dict:
    """One finished replay, in `paper-account.json` shape."""
    journal = desk['journal']
    summary = summarise([t['r_multiple'] for t in journal])

    return {
        'id': stable_id('bt', system.name, symbol, timeframe, len(rows)),
        'system': system.name,
        'setup_tag': system.setup_tag,
        'symbol': symbol,
        'interval': str(interval).upper(),
        'timeframe': timeframe,
        'source': record.get('source', ''),
        'proxy': record.get('proxy', ''),
        'bars': len(rows),
        'from': _iso(rows[0]['time']),
        'to': _iso(rows[-1]['time']),
        'ran_at': utcnow(),
        'costs': dict(costs),
        'trades': len(journal),
        # An unfinished trade is not evidence. Counted and reported, not booked.
        'still_open_at_end': 1 if desk['position'] is not None else 0,
        'balance': round(desk['balance'], 2),
        'starting_balance': starting_balance,
        'record': summary.to_dict(),
        'verdict': describe_edge(summary),
        'journal': journal,
    }


def _open(signal, entry_bar: dict, risk_currency: float, slippage_bps: float, index: int) -> dict | None:
    """
    Fill at the next bar's open, slipped against the direction of the trade.

    Returns None when the stop is on the wrong side of the actual fill — a gap
    through the level between the signal and the open. The order would have
    been refused live for the same reason, and inventing a fill here would be
    inventing the one trade that always looks good.
    """
    slip = entry_bar['open'] * slippage_bps / 10_000
    entry = entry_bar['open'] + slip if signal.direction == 'long' else entry_bar['open'] - slip

    distance = entry - signal.stop if signal.direction == 'long' else signal.stop - entry
    if distance <= 0:
        return None

    # Sizing falls out of the stop. This is the line that makes the study honest
    # about risk: a wide stop buys a small position, never a bigger loss.
    size = risk_currency / distance

    reward = abs(signal.target - entry)
    return {
        'direction': signal.direction,
        'entry': entry,
        'stop': signal.stop,
        'target': signal.target,
        'size': size,
        'risk_currency': risk_currency,
        'distance': distance,
        'planned_rr': round(reward / distance, 3) if distance else None,
        'opened_at': entry_bar['time'],
        'opened_index': index,
        'reason': signal.reason,
        'mae': 0.0,
        'mfe': 0.0,
    }


def _mark(position: dict, bar: dict, slippage_bps: float) -> dict | None:
    """
    Walk one bar against an open position.

    Updates MAE/MFE — the worst and best the trade ever showed, in R — because
    mistakes.py reads exactly those two numbers to tell a trade that was managed
    badly from one that was simply wrong. Without them the whole
    "you gave back a winner" family of detectors is blind on replayed trades.
    """
    long = position['direction'] == 'long'
    distance = position['distance']

    excursion_up = (bar['high'] - position['entry']) / distance
    excursion_down = (bar['low'] - position['entry']) / distance

    favourable = excursion_up if long else -excursion_down
    adverse = -excursion_down if long else excursion_up

    position['mfe'] = round(max(position['mfe'], favourable), 3)
    position['mae'] = round(min(position['mae'], -adverse), 3)

    hit_stop = bar['low'] <= position['stop'] if long else bar['high'] >= position['stop']
    hit_target = bar['high'] >= position['target'] if long else bar['low'] <= position['target']

    if hit_stop:
        # Rule 2: the stop wins ties. A bar that touched both is recorded as the
        # loss, because nothing in an OHLC bar says which came first and the
        # optimistic reading is how a losing system passes a backtest.
        slip = position['stop'] * slippage_bps / 10_000
        fill = position['stop'] - slip if long else position['stop'] + slip
        return {'price': fill, 'reason': 'stop', 'time': bar['time']}

    if hit_target:
        # A limit order: it fills at the price or it does not fill. No slippage.
        return {'price': position['target'], 'reason': 'target', 'time': bar['time']}

    return None


def _book(
    position: dict,
    closed: dict,
    balance: float,
    commission_bps: float,
    symbol: str,
    timeframe: str,
    system,
) -> tuple[dict, float]:
    """Turn a closed position into a journal row in the Node app's shape."""
    long = position['direction'] == 'long'
    move = closed['price'] - position['entry'] if long else position['entry'] - closed['price']

    gross = move * position['size']
    commission = (
        (position['entry'] + closed['price']) * position['size'] * commission_bps / 10_000
    )
    pnl = gross - commission
    r_multiple = pnl / position['risk_currency'] if position['risk_currency'] else 0.0

    balance += pnl

    trade = {
        'id': stable_id('t', symbol, system.name, position['opened_at']),
        'symbol': symbol,
        'timeframe': timeframe,
        'direction': position['direction'],
        'setup_tag': system.setup_tag,
        'datetime_utc': _iso(position['opened_at']),
        'closed_utc': _iso(closed['time']),
        'entry_price': round(position['entry'], 8),
        'exit_price': round(closed['price'], 8),
        'stop_price': round(position['stop'], 8),
        'target_price': round(position['target'], 8),
        'r_multiple': round(r_multiple, 4),
        'pnl_currency': round(pnl, 2),
        'risk_currency': round(position['risk_currency'], 2),
        'planned_rr': position['planned_rr'],
        'exit_reason': closed['reason'],
        # A mechanical system follows its own rules by construction. Saying so
        # honestly keeps the field meaningful: on the live record it means the
        # model admitted to going off-book, and that has to stay comparable.
        'followed_rules': True,
        'mae': position['mae'],
        'mfe': position['mfe'],
        'note': position['reason'],
        'error_tag': '',
        'entry_type': 'market',
    }

    return trade, balance


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


def save(result: dict) -> Path:
    """
    Write the run in `paper-account.json` shape.

    The shape is the point. `journal.load_trades(path)` reads this file with no
    special case, so every analysis the brain can do on the live account it can
    also do here.
    """
    path = runs_dir() / f'{result["id"]}.json'
    meta = {k: v for k, v in result.items() if k != 'journal'}

    write_json(
        path,
        {
            'version': 1,
            'kind': 'backtest',
            'balance': result['balance'],
            'openedAt': result['from'],
            'config': {
                'startingBalance': result['starting_balance'],
                'riskPct': result['costs']['risk_pct'],
            },
            'positions': [],
            'orders': [],
            'journal': result['journal'],
            'archives': [],
            # Everything that is not a trade lives under `meta`, where the
            # journal reader will simply ignore it.
            'meta': meta,
        },
    )

    # …and again on its own, because `library()` wants only this half.
    write_json(meta_path(result['id']), meta)
    return path


def meta_path(run_id: str) -> Path:
    """Where one run's summary lives, apart from its trades."""
    return runs_dir() / f'{run_id}.meta.json'


def load_run(run_id: str) -> dict | None:
    return read_json(runs_dir() / f'{run_id}.json', default=None)


def library() -> list[dict]:
    """
    Every run on disk, newest first, without the journals.

    Read from the `.meta.json` sidecars rather than the runs themselves. A run
    file carries its whole journal — a 5,000-trade replay is several megabytes —
    and the board wants nine numbers out of each one. Parsing every journal to
    reach them made a page load scale with how much backtesting had ever been
    done, which is exactly backwards: the answer it needs is the small half.

    A run saved before the sidecars existed still works; its summary is lifted
    out of the full file once and written beside it, so it costs the old price
    exactly once.
    """
    folder = runs_dir()
    if not folder.exists():
        return []

    out = []
    for path in folder.glob('*.json'):
        if path.name.endswith('.meta.json'):
            continue

        sidecar = meta_path(path.stem)
        meta = read_json(sidecar, default=None)

        if meta is None:
            record = read_json(path, default=None)
            if not record or record.get('kind') != 'backtest':
                continue
            meta = record.get('meta') or {}
            write_json(sidecar, meta)

        meta['learned'] = (folder / f'{meta.get("id", path.stem)}-brain' / 'rulebook.json').exists()
        out.append(meta)

    out.sort(key=lambda row: row.get('ran_at', ''), reverse=True)
    return out


# ---------------------------------------------------------------------------
# Learning from a run, without contaminating the live book
# ---------------------------------------------------------------------------


def learn(run_id: str) -> dict:
    """
    Run a full learning cycle against one backtest, in its own sandbox.

    This is a subprocess with `ZENIN_ACCOUNT` and `ZENIN_BRAIN` overridden, and
    that is not a workaround — config.py documents those variables as the
    supported way to point the package at a different record, which is exactly
    what the tests use. Reusing that seam means the cycle is the real one, with
    the real thresholds and the real permutation tests, and there is no second
    code path to keep in step.

    The live `brain-data/rulebook.json` is not opened. A rule proven across
    4,000 replayed trades is a fact about a system; the model's own rule book is
    a record of what *it* has done, and the two are not interchangeable.
    """
    path = runs_dir() / f'{run_id}.json'
    if not path.exists():
        raise FileNotFoundError(f'no backtest called {run_id}')

    sandbox = runs_dir() / f'{run_id}-brain'
    sandbox.mkdir(parents=True, exist_ok=True)

    # The strategy documents are shared: they are the user's writing, and a
    # backtest of a system named after one should be scored against it.
    strategies = config.PATHS.strategies_dir
    if strategies.exists():
        link = sandbox / 'strategies'
        if not link.exists():
            try:
                link.symlink_to(strategies, target_is_directory=True)
            except (OSError, NotImplementedError):
                # Windows without developer mode refuses symlinks. Not worth
                # failing a learning cycle over — the run is still scored, it
                # just will not be attached to a document.
                pass

    env = {
        'ZENIN_ROOT': str(config.PATHS.root),
        'ZENIN_ACCOUNT': str(path),
        'ZENIN_BRAIN': str(sandbox),
        # The live memory file is the model's, not this system's. A backtest has
        # no lessons of its own and should not borrow them.
        'ZENIN_MEMORY': str(sandbox / 'memory.json'),
        'PYTHONUNBUFFERED': '1',
    }

    import os

    completed = subprocess.run(
        # `--json` is a global flag on the parser, so it precedes the
        # subcommand rather than following it.
        [sys.executable, '-m', 'brain', '--json', 'reflect'],
        cwd=str(Path(__file__).resolve().parent.parent),
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        # Without this the parent decodes the child's stdout with the locale
        # encoding, which on Windows is cp1252. The child writes UTF-8 — cli.py
        # reconfigures its streams to guarantee it — so every em-dash in a rule
        # comes back as "â€"" and the corruption travels into the UI.
        encoding='utf-8',
        errors='replace',
        timeout=600,
    )

    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or 'the learning cycle failed')

    import json

    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as err:
        raise RuntimeError(f'the cycle produced unreadable output: {err}') from None


def combine(run_ids: list[str], name: str = 'combined') -> str:
    """
    Merge several runs into one record, so the systems can be compared.

    This is the study the individual runs cannot produce. `propose_from_cohorts`
    learns by measuring one group against *the rest of the book* — it finds a
    losing setup by noticing that everything else did better. A run containing a
    single `setup_tag` has no rest of the book, so that entire family of rules
    is unreachable no matter how many trades it holds.

    Merge three systems into one journal and the question becomes answerable:
    not "does trend-pullback lose money", which every run already knows, but
    "does it lose money *relative to the alternatives on the same candles*",
    which is the question that decides what to stop trading.

    Returns the id to hand to `learn()`.
    """
    if not run_ids:
        raise ValueError('nothing to combine')

    journal: list[dict] = []
    parts: list[dict] = []
    balance = 0.0
    starting = 0.0

    for run_id in run_ids:
        record = load_run(run_id)
        if not record:
            raise FileNotFoundError(f'no backtest called {run_id}')

        journal.extend(record.get('journal') or [])
        meta = record.get('meta') or {}
        parts.append(
            {
                'id': run_id,
                'system': meta.get('system'),
                'symbol': meta.get('symbol'),
                'timeframe': meta.get('timeframe'),
                'trades': meta.get('trades'),
            }
        )
        starting += float((record.get('config') or {}).get('startingBalance') or 0)
        balance += float(record.get('balance') or 0)

    # Chronological across all of them, so drawdown and the revenge-entry
    # detector — which reads the gap between one close and the next open — mean
    # what they say. Interleaving matters: two systems trading the same candles
    # produce a sequence neither of them saw alone.
    journal.sort(key=lambda row: str(row.get('closed_utc') or ''))

    tags = sorted({row.get('setup_tag', '') for row in journal})
    symbols = sorted({row.get('symbol', '') for row in parts if row.get('symbol')})

    write_json(
        runs_dir() / f'{name}.json',
        {
            'version': 1,
            'kind': 'backtest',
            'balance': round(balance, 2),
            'openedAt': journal[0].get('datetime_utc') if journal else '',
            'config': {'startingBalance': starting, 'riskPct': RISK_PCT},
            'positions': [],
            'orders': [],
            'journal': journal,
            'archives': [],
            'meta': {
                'id': name,
                'system': f'{len(parts)} systems',
                'setup_tags': tags,
                'symbol': ', '.join(symbols),
                'timeframe': 'mixed',
                'combined_from': parts,
                'trades': len(journal),
                'ran_at': utcnow(),
                'record': summarise([_r(row) for row in journal]).to_dict(),
                'verdict': describe_edge(summarise([_r(row) for row in journal])),
            },
        },
    )

    return name


def _r(row: dict) -> float:
    try:
        return float(row.get('r_multiple') or 0)
    except (TypeError, ValueError):
        return 0.0


def learned_rules(run_id: str) -> list[dict]:
    """The rule book a backtest produced, if it has been through `learn`."""
    book = read_json(runs_dir() / f'{run_id}-brain' / 'rulebook.json', default=None)
    return list(book.get('rules') or []) if book else []
