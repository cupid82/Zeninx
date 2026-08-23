"""
How your strategies did on one chart, at one timeframe.

That scope is the whole design and it is deliberate. A verdict is only ever
about the market it was measured on: "turtle soup loses" is not a fact, and
"turtle soup lost 1,403 trades on BTCUSD 15m over two years" is. Averaging
several charts together produces a number describing no chart anybody trades,
and picking the best of them lets a four-trade fluke on one series speak for a
method that failed over thousands of bars elsewhere.

So the board answers one question at a time. Pick BTCUSD 15m, or XAUUSD 5m, and
every row is that chart. Change the chart and the whole board changes with it.

The four verdicts are `stats.describe_edge` turned into buckets, in its order
and at its thresholds — nothing is invented here:

    describe_edge                                  bucket
    ------------------------------------------     ----------
    "No closed trades yet."                        untested
    "N trades - too few to judge."   (n < 20)      unproven
    "This is losing money."         (exp <= 0)     losing
    "not yet distinguishable from luck." (t < 2)   promising
    "Holding up so far."                (t >= 2)   working

The asymmetry between `losing` and `working` is inherited, not chosen: a
strategy is called losing on the sign of its expectancy alone, while calling one
*working* additionally demands t >= 2. Being wrong about a loser costs a
strategy you could have rewritten. Being wrong about a winner costs the account.

Won and lost are reported as counts, not only as a rate. "38.9% won" and
"1,169 won, 1,836 lost" are the same fact, and the second is the one that tells
you whether the first is worth reading.
"""

from __future__ import annotations

from . import backtest, candles, strategies, systems


#: Fewer closed trades than this and no verdict is offered. Matches the
#: `n < 20` branch of `stats.describe_edge` exactly.
MIN_TRADES_TO_JUDGE = 20

#: t-statistic a positive expectancy must clear to be called working rather
#: than promising. Also `stats.describe_edge`.
MIN_T_STAT = 2.0

#: Presentation order — the actionable failures at the top rather than buried
#: under the winners.
ORDER = ['losing', 'unproven', 'untested', 'promising', 'working']

LABELS = {
    'working': 'Working',
    'promising': 'Promising',
    'losing': 'Losing',
    'unproven': 'Too few trades',
    'untested': 'No trades',
}

BLURBS = {
    'working': 'Positive expectancy that clears t >= 2. The only bucket worth risking money on.',
    'promising': 'Makes money so far, but not yet distinguishable from luck. Needs more trades.',
    'losing': 'Negative expectancy on a real sample. More of the same loses more.',
    'unproven': f'Under {MIN_TRADES_TO_JUDGE} trades. A description of what happened, not a prediction.',
    'untested': 'Nothing to judge on this chart — either not replayed yet, or it stood aside on every bar.',
}


def classify(record: dict | None) -> str:
    """
    One run's verdict, as a bucket.

    `record` is the `record` block of a backtest — the same dict
    `stats.Summary` produces. None, or a run with no trades, is `untested`.
    """
    if not record:
        return 'untested'

    n = record.get('n') or 0
    if n == 0:
        return 'untested'
    if n < MIN_TRADES_TO_JUDGE:
        return 'unproven'

    expectancy = record.get('expectancy')
    if expectancy is None:
        return 'unproven'
    # Sign first, before any significance test — a strategy that loses on every
    # trade has no standard error and therefore no t-statistic, and "no
    # t-statistic" must never read as "no verdict".
    if expectancy <= 0:
        return 'losing'

    t_stat = record.get('t_stat')
    if t_stat is None or t_stat < MIN_T_STAT:
        return 'promising'
    return 'working'


def build(symbol: str, interval: str) -> dict:
    """
    Every strategy, replayed on this one series, worst first.

    Always one row per strategy document, whether or not it has been replayed
    yet. A strategy dropping off the list because it has no result would turn
    the board into a list of *runs*, and the question being asked is about the
    strategies.
    """
    bare = candles.normalise(symbol)
    label = candles.interval_spec(interval)['label']

    # The runs for this series and no other. A run is keyed by system, symbol
    # and timeframe, so there is at most one per strategy here.
    mine: dict[str, dict] = {}
    for run in backtest.library():
        if run.get('combined_from'):
            continue
        if run.get('symbol') != bare or run.get('timeframe') != label:
            continue
        name = run.get('system')
        if name:
            mine[name] = run

    # The documents, so a row carries the title Strategy mode shows and the
    # source it came from. Joined by name, which is one to one by construction —
    # see the note at the top of systems.py.
    documents = {doc.name: doc for doc in strategies.load_strategies()}

    rows = []
    for name, system in systems.SYSTEMS.items():
        run = mine.get(name)
        record = (run or {}).get('record') or {}
        verdict = classify(record)
        document = documents.get(name)

        rows.append(
            {
                'system': name,
                'setup_tag': system.setup_tag,
                'description': system.description,
                'needs': system.needs,
                'title': getattr(document, 'title', '') or name,
                'source': getattr(document, 'source', ''),
                'markets': list(getattr(document, 'markets', None) or []),
                'timeframes': list(getattr(document, 'timeframes', None) or []),
                'verdict': verdict,
                'label': LABELS[verdict],
                'replayed': run is not None,
                'run': (run or {}).get('id', ''),
                'ran_at': (run or {}).get('ran_at', ''),
                'bars': (run or {}).get('bars') or 0,
                'learned': bool((run or {}).get('learned')),
                'trades': record.get('n') or 0,
                'wins': record.get('wins') or 0,
                'losses': record.get('losses') or 0,
                'win_rate': record.get('win_rate'),
                'expectancy': record.get('expectancy'),
                'total_r': record.get('total_r'),
                'profit_factor': record.get('profit_factor'),
                't_stat': record.get('t_stat'),
                'max_drawdown_r': record.get('max_drawdown_r'),
                'avg_win': record.get('avg_win'),
                'avg_loss': record.get('avg_loss'),
                'longest_loss_streak': record.get('longest_loss_streak') or 0,
            }
        )

    # Worst first: the failures are the actionable half, and burying them under
    # the winners is how a dashboard starts flattering its owner.
    rows.sort(key=lambda row: (ORDER.index(row['verdict']), -(row['trades'] or 0)))

    counts = {name: 0 for name in ORDER}
    for row in rows:
        counts[row['verdict']] += 1

    return {
        'symbol': bare,
        'interval': str(interval),
        'timeframe': label,
        # What this instrument is charged, so the page can say it rather than
        # leaving the reader to assume every market pays the same.
        'market': backtest.market_of(bare),
        'costs': backtest.costs_for(bare),
        'counts': counts,
        'labels': LABELS,
        'blurbs': BLURBS,
        'order': ORDER,
        'strategies': rows,
        'coded': len(rows),
        'documented': _document_gap(),
        'totals': {
            'replayed': sum(1 for row in rows if row['replayed']),
            'trades': sum(row['trades'] for row in rows),
            'wins': sum(row['wins'] for row in rows),
            'losses': sum(row['losses'] for row in rows),
        },
        'thresholds': {'min_trades': MIN_TRADES_TO_JUDGE, 'min_t_stat': MIN_T_STAT},
    }


def _document_gap() -> dict:
    """
    Which written strategies have executable code, and which do not.

    `setup_tag` is the join, exactly as it is everywhere else: a document is
    covered when one of its `setup_tags` is the tag some system writes.
    """
    coded_tags = {system.setup_tag for system in systems.SYSTEMS.values()}

    covered, uncovered = [], []
    for doc in strategies.load_strategies():
        # The 00-* files are doctrine — when to stand aside, how to size — not
        # setups, and there is nothing about them to replay. They are excluded
        # by their filename prefix rather than by having no setup tags, because
        # `parse_strategy` defaults an absent `setup_tags` to the document name
        # and so no document ever actually has none.
        if doc.name.startswith('00-'):
            continue
        tags = set(doc.setup_tags or [])
        entry = {'name': doc.name, 'setup_tags': sorted(tags)}
        (covered if tags & coded_tags else uncovered).append(entry)

    return {
        'total': len(covered) + len(uncovered),
        'covered': sorted(covered, key=lambda d: d['name']),
        'uncovered': sorted(uncovered, key=lambda d: d['name']),
    }
