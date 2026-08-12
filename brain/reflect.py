"""
The learning cycle.

One function, run after trades close — from the CLI, a scheduled task, or the
Node app once it is wired up. It reads the record, works out what it says,
updates the rule book, and writes down what changed.

    trades ──> mistakes ──> proposals ─┐
           ──> cohorts   ──> proposals ─┼──> reconcile ──> rule book
                                        │
    strategies ──> evidence ────────────┘

The cycle is idempotent. Running it twice on the same journal produces the same
book, because rule ids are derived from what the rule is about and the
permutation tests are seeded. That matters more than it sounds: a learning
system whose conclusions drift when nothing changed cannot be debugged, and
cannot be trusted when it says something has changed.
"""

from __future__ import annotations

from . import config, journal, mistakes as mistakes_mod, rules as rules_mod, strategies as strategies_mod
from .jsonstore import read_json, write_json
from .models import utcnow
from .stats import describe_edge, summarise


def run_cycle(seed: int | None = None, quiet: bool = True) -> dict:
    """
    One full pass. Returns a report of what it found and what it changed.

    Safe to run on an empty account: everything downstream is empty-tolerant and
    the report says plainly that there is nothing to learn from yet, which is
    the correct answer rather than an error.
    """
    config.PATHS.ensure()

    trades = journal.load_trades()
    overall = summarise([t.r_multiple for t in trades])

    found = mistakes_mod.detect(trades)
    tally = mistakes_mod.tally(found)

    strategies = strategies_mod.build_index(trades)
    orphans = strategies_mod.unmatched_setups(strategies, trades)

    proposals = []
    if len(trades) >= config.MIN_EVIDENCE:
        proposals.extend(rules_mod.propose_from_mistakes(trades, found, seed=seed))
        proposals.extend(rules_mod.propose_from_cohorts(trades, seed=seed))

    book, changes = rules_mod.reconcile(
        rules_mod.load_rulebook(), proposals, trades, found, seed=seed
    )
    rules_mod.save_rulebook(book)

    write_json(
        config.PATHS.mistakes,
        {
            'version': 1,
            'updated': utcnow(),
            'trades_examined': len(trades),
            'tally': tally,
            'mistakes': [m.to_dict() for m in found],
        },
    )

    report = {
        'at': utcnow(),
        'trades': len(trades),
        'record': overall.to_dict(),
        'verdict': describe_edge(overall),
        'mistakes': {
            'total': len(found),
            'tally': {code: bucket['count'] for code, bucket in tally.items()},
            'cost_r': {code: bucket['cost_r'] for code, bucket in tally.items() if bucket['cost_r']},
        },
        'rules': rules_mod.summarise_book(book),
        'changes': changes,
        'strategies': {
            'count': len(strategies),
            'scored': {s.name: s.verdict.get('trades', 0) for s in strategies},
            'unmatched_setup_tags': orphans,
        },
        'ready': len(trades) >= config.MIN_EVIDENCE,
    }

    _append_cycle(report)

    if not quiet:
        print(format_report(report))

    return report


def _append_cycle(report: dict) -> None:
    """Keep a rolling history of cycles, so the brain's own progress is visible."""
    store = read_json(config.PATHS.cycles, default=None) or {'version': 1, 'cycles': []}

    store['cycles'].append(
        {
            'at': report['at'],
            'trades': report['trades'],
            'expectancy': report['record'].get('expectancy'),
            'total_r': report['record'].get('total_r'),
            'mistakes': report['mistakes']['total'],
            'active_rules': report['rules']['active'],
            'promoted': report['changes']['promoted'],
            'retired': report['changes']['retired'],
        }
    )
    store['cycles'] = store['cycles'][-200:]
    store['updated'] = report['at']

    write_json(config.PATHS.cycles, store)


def format_report(report: dict) -> str:
    """The cycle, as something worth reading in a terminal."""
    record = report['record']
    lines = [
        '',
        f'  Learning cycle — {report["at"]}',
        '  ' + '─' * 58,
        f'  Trades examined     {report["trades"]}',
    ]

    if not report['ready']:
        lines += [
            '',
            f'  Not enough closed trades yet. The brain needs {config.MIN_EVIDENCE} before it',
            '  will draw any conclusion, and it will not invent one to look busy.',
            '',
        ]
        return '\n'.join(lines)

    lines += [
        f'  Expectancy          {record["expectancy"]}R over {record["n"]} trades',
        f'  Total               {record["total_r"]}R, max drawdown {record["max_drawdown_r"]}R',
        f'  Verdict             {report["verdict"]}',
        '',
        f'  Mistakes found      {report["mistakes"]["total"]}',
    ]

    for code, count in report['mistakes']['tally'].items():
        cost = report['mistakes']['cost_r'].get(code)
        label = mistakes_mod.TYPES[code].label if code in mistakes_mod.TYPES else code
        suffix = f'  (cost ≈ {cost}R)' if cost else ''
        lines.append(f'    {count:>3}  {label}{suffix}')

    book = report['rules']
    changes = report['changes']
    lines += [
        '',
        f'  Rule book           {book["active"]} active, {book["candidate"]} candidate, '
        f'{book["retired"]} retired',
    ]

    for label, key in (('promoted', 'promoted'), ('retired', 'retired'), ('revived', 'revived')):
        if changes[key]:
            lines.append(f'    {label}: {", ".join(changes[key])}')

    strategies = report['strategies']
    if strategies['count']:
        lines += ['', f'  Strategies          {strategies["count"]} documents']
        for name, count in strategies['scored'].items():
            lines.append(f'    {count:>3} trades  {name}')

    if strategies['unmatched_setup_tags']:
        lines += ['', '  Setup tags with no strategy document:']
        for tag, count in list(strategies['unmatched_setup_tags'].items())[:8]:
            lines.append(f'    {count:>3}  "{tag}"')

    lines.append('')
    return '\n'.join(lines)
