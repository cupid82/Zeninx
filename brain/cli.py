"""
The command line.

    python -m brain demo                 see it work on invented trades
    python -m brain reflect              run a learning cycle
    python -m brain brief XAUUSD 15      what the model would read
    python -m brain rules [--all]        the rule book
    python -m brain mistakes             what keeps going wrong
    python -m brain record               the account, in R
    python -m brain strategies           documents and how they are doing
    python -m brain new "name"           scaffold a strategy document
    python -m brain serve [--port 877]   HTTP, for the Node app
    python -m brain selftest             prove the statistics are sound

Every command takes --json for the machine-readable form, so the same tool
serves a person reading a terminal and a script parsing output.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import config, journal, mistakes as mistakes_mod, reflect
from . import rules as rules_mod, strategies as strategies_mod
from .brief import build as build_brief
from .stats import describe_edge, summarise


def _use_utf8() -> None:
    """
    Make stdout able to carry the characters this CLI prints.

    A Windows console defaults to cp1252, which cannot encode the box rules,
    arrows and bullets used in the reports — and the failure mode is a
    UnicodeEncodeError that kills the command rather than a cosmetic glitch.
    `errors='replace'` means a terminal that genuinely cannot render a glyph
    shows a placeholder instead of taking the process down.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError, OSError):
            # Already wrapped, or not a real stream — printing still works.
            pass


def _out(payload, as_json: bool, text: str = '') -> int:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    else:
        print(text)
    return 0


def cmd_reflect(args) -> int:
    report = reflect.run_cycle(seed=args.seed)
    return _out(report, args.json, reflect.format_report(report))


def cmd_brief(args) -> int:
    brief = build_brief(args.symbol or '', args.interval or '')
    header = (
        f'\n  Brief for {brief["symbol"] or "any symbol"} '
        f'— {brief["characters"]} characters\n'
        + '  ' + '─' * 58 + '\n'
    )
    return _out(brief, args.json, header + brief['text'] + '\n')


def cmd_rules(args) -> int:
    book = rules_mod.load_rulebook()
    shown = book if args.all else [r for r in book if r.state != 'retired']
    shown.sort(key=lambda r: (r.state != 'active', -abs(r.effect_r)))

    if args.json:
        return _out([r.to_dict() for r in shown], True)

    if not shown:
        print('\n  No rules yet. Run `python -m brain reflect` once trades have closed.\n')
        return 0

    lines = ['', f'  Rule book — {len(shown)} shown', '  ' + '─' * 58]
    for rule in shown:
        marker = {'active': '●', 'candidate': '○', 'retired': '×'}.get(rule.state, '?')
        lines.append('')
        lines.append(f'  {marker} [{rule.state}] {rule.id}   {rule.code} / {rule.scope}')
        lines.append(f'    {rule.text}')
        lines.append(
            f'    evidence: {rule.sample} trades, effect {rule.effect_r:+.2f}R, p={rule.p_value:g}'
        )
        if rule.state == 'retired' and rule.retired_reason:
            lines.append(f'    retired: {rule.retired_reason}')

    lines.append('')
    print('\n'.join(lines))
    return 0


def cmd_mistakes(args) -> int:
    trades = journal.load_trades()
    found = mistakes_mod.detect(trades)
    tally = mistakes_mod.tally(found)

    if args.json:
        return _out({'tally': tally, 'mistakes': [m.to_dict() for m in found]}, True)

    if not found:
        print(f'\n  Nothing flagged across {len(trades)} closed trades.\n')
        return 0

    lines = ['', f'  {len(found)} flags across {len(trades)} closed trades', '  ' + '─' * 58]
    for code, bucket in tally.items():
        meaning = mistakes_mod.TYPES[code].meaning if code in mistakes_mod.TYPES else ''
        cost = f'  ·  cost ≈ {bucket["cost_r"]}R' if bucket['cost_r'] else ''
        lines += ['', f'  {bucket["count"]}×  {bucket["label"]}{cost}']
        if meaning:
            lines.append(f'      {meaning.format(threshold=_threshold(code))}')
        if bucket['symbols']:
            worst = ', '.join(f'{s} ×{n}' for s, n in sorted(bucket['symbols'].items(), key=lambda x: -x[1]))
            lines.append(f'      {worst}')

    lines.append('')
    print('\n'.join(lines))
    return 0


def _threshold(code: str) -> str:
    return {
        'gave_back_winner': f'{config.GAVE_BACK_R:g}',
        'near_miss_win': f'{config.NEAR_MISS_R:g}',
        'poor_rr': f'{config.MIN_PLANNED_RR:g}',
        'revenge_entry': f'{config.REVENGE_MINUTES}',
    }.get(code, '')


def cmd_record(args) -> int:
    trades = journal.load_trades()
    summary = summarise([t.r_multiple for t in trades])
    snapshot = journal.account_snapshot()

    if args.json:
        return _out({'account': snapshot, 'record': summary.to_dict()}, True)

    if not trades:
        print('\n  No closed trades yet.\n')
        return 0

    lines = [
        '',
        f'  Balance ${snapshot["balance"]:.2f} from ${snapshot["starting_balance"]:.2f}',
        '  ' + '─' * 58,
        f'  {summary.n} closed · {summary.wins}W / {summary.losses}L · {summary.win_rate}% won',
        f'  Expectancy   {summary.expectancy}R    total {summary.total_r}R',
        f'  Avg win      {summary.avg_win}R       avg loss {summary.avg_loss}R',
        f'  Profit factor {summary.profit_factor}   t-stat {summary.t_stat}',
        f'  Max drawdown {summary.max_drawdown_r}R  worst streak {summary.longest_loss_streak}',
        '',
        f'  {describe_edge(summary)}',
        '',
    ]
    print('\n'.join(lines))
    return 0


def cmd_strategies(args) -> int:
    trades = journal.load_trades()
    docs = strategies_mod.build_index(trades)
    orphans = strategies_mod.unmatched_setups(docs, trades)

    if args.json:
        return _out({'strategies': [s.to_dict() for s in docs], 'unmatched': orphans}, True)

    lines = ['', f'  {len(docs)} strategy documents in {config.PATHS.strategies_dir}', '  ' + '─' * 58]

    if not docs:
        lines += [
            '',
            '  None yet. Scaffold one with:',
            '      python -m brain new "liquidity sweep reversal"',
            '',
        ]
        print('\n'.join(lines))
        return 0

    for strategy in docs:
        verdict = strategy.verdict or {}
        lines += [
            '',
            f'  {strategy.name}',
            f'    markets: {", ".join(strategy.markets) or "any"}   '
            f'tags: {", ".join(strategy.setup_tags)}',
            f'    {verdict.get("verdict", "not evaluated")}',
        ]

    if orphans:
        lines += ['', '  Setup tags in the journal with no document:']
        for tag, count in list(orphans.items())[:10]:
            lines.append(f'    {count:>3}  "{tag}"')

    lines.append('')
    print('\n'.join(lines))
    return 0


def cmd_new(args) -> int:
    try:
        path = strategies_mod.scaffold(args.name)
    except FileExistsError as err:
        print(f'  {err}')
        return 1
    print(f'\n  Wrote {path}\n  Fill it in, then run: python -m brain reflect\n')
    return 0


def cmd_demo(args) -> int:
    from .demo import run

    print(run())
    return 0


def cmd_serve(args) -> int:
    from .service import serve

    serve(port=args.port)
    return 0


def cmd_selftest(args) -> int:
    import unittest

    from . import tests

    suite = unittest.defaultTestLoader.loadTestsFromModule(tests)
    result = unittest.TextTestRunner(verbosity=2 if not args.json else 0).run(suite)
    return 0 if result.wasSuccessful() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='python -m brain',
        description="Qwen's brain — the part that learns from the trading record.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument('--json', action='store_true', help='machine-readable output')
    parser.add_argument('--seed', type=int, default=None, help='override the permutation seed')

    sub = parser.add_subparsers(dest='command')

    sub.add_parser('reflect', help='run a learning cycle').set_defaults(func=cmd_reflect)

    brief = sub.add_parser('brief', help='what the model would read before trading')
    brief.add_argument('symbol', nargs='?', default='')
    brief.add_argument('interval', nargs='?', default='')
    brief.set_defaults(func=cmd_brief)

    rules = sub.add_parser('rules', help='the rule book')
    rules.add_argument('--all', action='store_true', help='include retired rules')
    rules.set_defaults(func=cmd_rules)

    sub.add_parser('demo', help='see it work on invented trades').set_defaults(func=cmd_demo)
    sub.add_parser('mistakes', help='what keeps going wrong').set_defaults(func=cmd_mistakes)
    sub.add_parser('record', help='the account, in R').set_defaults(func=cmd_record)
    sub.add_parser('strategies', help='documents and how they are doing').set_defaults(func=cmd_strategies)

    new = sub.add_parser('new', help='scaffold a strategy document')
    new.add_argument('name')
    new.set_defaults(func=cmd_new)

    serve = sub.add_parser('serve', help='HTTP, for the Node app')
    serve.add_argument('--port', type=int, default=8077)
    serve.set_defaults(func=cmd_serve)

    sub.add_parser('selftest', help='prove the statistics are sound').set_defaults(func=cmd_selftest)

    return parser


def main(argv: list[str] | None = None) -> int:
    _use_utf8()

    parser = build_parser()
    args = parser.parse_args(argv)

    if not getattr(args, 'func', None):
        parser.print_help()
        return 0

    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
    except Exception as err:  # noqa: BLE001 — a CLI should not traceback at a user
        print(f'\n  error: {err}\n', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
