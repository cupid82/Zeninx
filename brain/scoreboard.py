"""
How many systems work, and how many do not.

Resources mode could already show one backtest at a time, which answers "how
did this system do" and never answers the question actually worth asking:
*of everything I have written, what survives?* That question needs every run
compared on one ladder, and the ladder has to be the same one the rest of the
brain uses or the page and the CLI will quietly disagree about the same
numbers.

So nothing is invented here. The four verdicts below are `stats.describe_edge`
turned into buckets, in its order and at its thresholds:

    describe_edge                                  bucket
    ------------------------------------------     ----------
    "No closed trades yet."                        untested
    "N trades - too few to judge."   (n < 20)      unproven
    "This is losing money."         (exp <= 0)     losing
    "not yet distinguishable from luck." (t < 2)   promising
    "Holding up so far."                (t >= 2)   working

The asymmetry between `losing` and `working` is deliberate and is inherited,
not chosen: a system is called losing on the sign of its expectancy alone,
while calling one *working* additionally demands t >= 2. Being wrong about a
loser costs a strategy you could have rewritten. Being wrong about a winner
costs the account.

A system with several runs is judged on **all of them at once** — the trades
pooled, the verdict taken on the total. That is a correction. This module used
to judge a system on its best run, with a note warning that ranking a small
sample above a large one "would let any system launder a real failure behind a
fluke on some other timeframe". The ranking did exactly that: it put `promising`
above `losing`, so a method that lost 8,255 trades across two 15-minute series
was reported as promising on the strength of 29 trades of daily gold.

The pooled figures are exact, not averaged — see `stats.pool`. Total R over
total trades is the expectancy; the variance adds each run's own spread to the
spread between them. Two figures cannot be pooled because they depend on the
order the trades arrived in, and there is no order that interleaves gold with
BTC: `max_drawdown_r` and `longest_loss_streak` are reported as the worst any
single run produced, which is a real number about a real market.

What the old rule was protecting is kept, and kept where it belongs: a method
written for daily gold should not be buried by a hostile 15-minute series. Every
run is returned under `runs_detail` and the page shows them side by side, so
"loses overall, works on XAUUSD 1D" is visible on the row rather than being the
headline the row leads with.

Won and lost are reported as counts, not only as a rate. "38.9% won" and
"1,169 won, 1,836 lost" are the same fact, and the second is the one that tells
you whether the first is worth reading.
"""

from __future__ import annotations

from . import backtest, strategies, systems
from .stats import pool


def _run_row(run: dict) -> dict:
    """One replay, flattened to the numbers the page prints."""
    record = run.get('record') or {}
    return {
        'id': run.get('id', ''),
        'symbol': run.get('symbol', ''),
        'timeframe': run.get('timeframe', ''),
        'bars': run.get('bars') or 0,
        'from': run.get('from', ''),
        'to': run.get('to', ''),
        'trades': record.get('n') or 0,
        'wins': record.get('wins') or 0,
        'losses': record.get('losses') or 0,
        'win_rate': record.get('win_rate'),
        'expectancy': record.get('expectancy'),
        'total_r': record.get('total_r'),
        'profit_factor': record.get('profit_factor'),
        't_stat': record.get('t_stat'),
        'max_drawdown_r': record.get('max_drawdown_r'),
        'verdict': classify(record),
    }


#: Fewer closed trades than this and no verdict is offered. Matches the
#: `n < 20` branch of `stats.describe_edge` exactly.
MIN_TRADES_TO_JUDGE = 20

#: t-statistic a positive expectancy must clear to be called working rather
#: than promising. Also `stats.describe_edge`.
MIN_T_STAT = 2.0

#: Presentation order, which is a different question — it puts the actionable
#: failures at the top rather than burying them under the winners.
ORDER = ['losing', 'unproven', 'untested', 'promising', 'working']

LABELS = {
    'working': 'Working',
    'promising': 'Promising',
    'losing': 'Losing',
    'unproven': 'Too few trades',
    'untested': 'Never replayed',
}

BLURBS = {
    'working': 'Positive expectancy that clears t >= 2. The only bucket worth risking money on.',
    'promising': 'Makes money so far, but not yet distinguishable from luck. Needs more trades.',
    'losing': 'Negative expectancy on a real sample. More of the same loses more.',
    'unproven': f'Under {MIN_TRADES_TO_JUDGE} trades. A description of what happened, not a prediction.',
    'untested': 'Has code but has never been replayed, or produced no trades.',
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
    # Sign first, before any significance test — a system that loses on every
    # trade has no standard error and therefore no t-statistic, and "no
    # t-statistic" must never read as "no verdict".
    if expectancy <= 0:
        return 'losing'

    t_stat = record.get('t_stat')
    if t_stat is None or t_stat < MIN_T_STAT:
        return 'promising'
    return 'working'


def _largest(runs: list[dict]) -> dict | None:
    """
    The run with the most trades — the one the detail panel opens on.

    Not a verdict any more; the verdict comes from all the runs pooled. This
    only decides which single replay is worth linking to, and the biggest
    sample is the most informative one to read.
    """
    if not runs:
        return None
    return max(runs, key=lambda run: (run.get('record') or {}).get('n') or 0)


def build() -> dict:
    """
    Every coded system, bucketed, plus what has no code at all.

    The `documented` half is the honest denominator. Counting only what was
    coded would report "13 systems, 0 working" and hide that two thirds of the
    written strategies were never in the running.
    """
    all_runs = backtest.library()

    by_system: dict[str, list[dict]] = {}
    for run in all_runs:
        # A `compare` run is an aggregate of other runs, not a system.
        if run.get('combined_from'):
            continue
        name = run.get('system')
        if name:
            by_system.setdefault(name, []).append(run)

    # The documents, so a row can carry the title Strategy mode shows and the
    # source it came from. Joined by name, which is one to one by construction —
    # see the note at the top of systems.py.
    documents = {doc.name: doc for doc in strategies.load_strategies()}

    rows = []
    for name, system in systems.SYSTEMS.items():
        runs = by_system.get(name, [])
        biggest = _largest(runs)
        # Everything this strategy has ever been replayed on, added together.
        record = pool([run.get('record') or {} for run in runs]).to_dict()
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
                'runs': len(runs),
                'best_run': (biggest or {}).get('id', ''),
                'symbol': (biggest or {}).get('symbol', ''),
                'timeframe': (biggest or {}).get('timeframe', ''),
                'trades': record.get('n') or 0,
                'wins': record.get('wins') or 0,
                'losses': record.get('losses') or 0,
                'expectancy': record.get('expectancy'),
                'total_r': record.get('total_r'),
                'win_rate': record.get('win_rate'),
                'profit_factor': record.get('profit_factor'),
                't_stat': record.get('t_stat'),
                'max_drawdown_r': record.get('max_drawdown_r'),
                # Every market this strategy has been replayed on, biggest
                # sample first — so "it loses" can be checked against "on what".
                'runs_detail': sorted(
                    (_run_row(run) for run in runs), key=lambda row: -(row['trades'] or 0)
                ),
            }
        )

    # Worst first: the failures are the actionable half, and burying them under
    # the winners is how a dashboard starts flattering its owner.
    rows.sort(key=lambda row: (ORDER.index(row['verdict']), -(row['trades'] or 0)))

    counts = {name: 0 for name in ORDER}
    for row in rows:
        counts[row['verdict']] += 1

    # Every distinct series anything has been replayed over. The page uses it to
    # say which markets the verdicts rest on, because "12 losing" means
    # something quite different when all twelve are the same symbol.
    series = set()
    for run in all_runs:
        # Merged `compare` runs report a timeframe of "mixed", which is not a
        # market anybody replayed anything on.
        if run.get('symbol') and not run.get('combined_from'):
            series.add((run['symbol'], run.get('timeframe', '')))

    return {
        'counts': counts,
        'labels': LABELS,
        'blurbs': BLURBS,
        'order': ORDER,
        'systems': rows,
        'coded': len(rows),
        'documented': _document_gap(),
        'tested_on': [
            {'symbol': symbol, 'timeframe': timeframe}
            for symbol, timeframe in sorted(series)
        ],
        'totals': {
            'trades': sum(row['trades'] for row in rows),
            'wins': sum(row['wins'] for row in rows),
            'losses': sum(row['losses'] for row in rows),
            'replayed': sum(1 for row in rows if row['runs']),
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
