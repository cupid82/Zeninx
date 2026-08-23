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

  Learning from history rather than waiting for it:

    python -m brain data BTCUSD 15       download and cache years of candles
    python -m brain library              what is in the candle store
    python -m brain systems              the strategies that can be replayed
    python -m brain backtest sweep-displacement-reversal BTCUSD 15
    python -m brain runs                 past backtests
    python -m brain parity               prove the Python indicators match market.js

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


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


def cmd_data(args) -> int:
    from . import candles as candles_mod

    where = candles_mod.route(args.symbol)
    print(f'\n  {candles_mod.normalise(args.symbol)} {args.interval} from {where["source"]} ({where["ticker"]})')
    if where['proxy']:
        print(f'  proxy: {where["proxy"]}')

    def progress(n: int) -> None:
        # Binance pages a thousand at a time and a multi-year pull is a minute
        # of silence otherwise.
        print(f'\r  {n:>8} bars…', end='', flush=True)

    record = candles_mod.download(args.symbol, args.interval, years=args.years, progress=progress)
    cover = candles_mod.coverage(record)

    print(f'\r  {record["count"]} bars, {cover["from"]} to {cover["to"]} ({cover["days"]} days)      ')
    if cover['note']:
        print(f'  note: {cover["note"]}')
    print(f'  cached at {candles_mod.store_path(args.symbol, args.interval)}\n')

    return _out(record | {'candles': f'{record["count"]} rows'}, args.json) if args.json else 0


def cmd_library(args) -> int:
    from . import candles as candles_mod

    rows = candles_mod.library()
    if args.json:
        return _out(rows, True)

    if not rows:
        print('\n  Nothing downloaded yet.  python -m brain data BTCUSD 15\n')
        return 0

    lines = ['', f'  Candle store — {len(rows)} series', '  ' + '─' * 66]
    for row in rows:
        lines.append(
            f'  {row["symbol"]:<9} {row["label"]:<4} {row["count"]:>8} bars  '
            f'{row["from"]} → {row["to"]}  ({row["days"]}d, {row["source"]})'
        )
        if row['note']:
            lines.append(f'  {"":<9} {"":<4} {row["note"]}')
    lines.append('')
    print('\n'.join(lines))
    return 0


def cmd_store(args) -> int:
    """
    Where candles are kept, and — with --migrate — moving them there.

    Migration is a copy, never a move. The disk files are left exactly where
    they were so that a half-finished upload cannot lose a series that took a
    minute to download; deleting them is a separate, deliberate act once the
    listing shows the bars really did land.
    """
    from . import candles as candles_mod
    from . import store as store_mod
    from .jsonstore import read_json

    state = store_mod.status()

    if not args.migrate:
        if args.json:
            return _out(state, True)
        print(f'\n  Backend: {state["backend"]}')
        print(f'  {state["detail"]}\n')
        return 0

    if state['backend'] != 'mongo':
        print(f'\n  Cannot migrate — not connected to Mongo.\n  {state["detail"]}\n')
        return 1

    folder = candles_mod.store_dir()
    files = sorted(folder.glob('*.json')) if folder.exists() else []
    if not files:
        print('\n  No local candle files to migrate.\n')
        return 0

    print(f'\n  Migrating {len(files)} series to Mongo ({state["db"]})\n')
    moved = 0
    for path in files:
        record = read_json(path, default=None)
        if not record or not record.get('candles'):
            print(f'  {path.name:<22} skipped — unreadable or empty')
            continue
        store_mod.save_series(record)
        moved += 1
        print(f'  {path.name:<22} {record.get("count", 0):>8} bars  ->  mongo')

    after = store_mod.status()
    print(f'\n  {moved} series uploaded. {after["detail"]}')
    print(f'  Local files left in place: {folder}\n')
    return 0


def cmd_systems(args) -> int:
    from . import systems as systems_mod

    rows = systems_mod.listing()
    if args.json:
        return _out(rows, True)

    lines = ['', f'  {len(rows)} systems', '  ' + '─' * 66]
    for row in rows:
        lines += ['', f'  {row["name"]}   (setup_tag: {row["setup_tag"]})', f'    {row["description"]}']
    lines.append('')
    print('\n'.join(lines))
    return 0


def cmd_backtest(args) -> int:
    from . import backtest as backtest_mod

    # Only override what was actually asked for; `None` here means "use the
    # engine's documented default", not "zero costs".
    overrides = {
        key: value
        for key, value in (
            ('commission_bps', args.commission),
            ('slippage_bps', args.slippage),
            ('risk_pct', args.risk),
        )
        if value is not None
    }

    result = backtest_mod.run(args.system, args.symbol, args.interval, **overrides)
    path = backtest_mod.save(result)

    report = None
    if not args.no_learn:
        report = backtest_mod.learn(result['id'])

    if args.json:
        return _out({'run': {k: v for k, v in result.items() if k != 'journal'}, 'learned': report}, True)

    record = result['record']
    lines = [
        '',
        f'  {result["system"]} on {result["symbol"]} {result["timeframe"]}',
        '  ' + '─' * 66,
        f'  Replayed            {result["bars"]} bars, {result["from"][:10]} to {result["to"][:10]}',
        f'  Trades              {result["trades"]}'
        + (f'  ({result["still_open_at_end"]} still open at the end, not counted)' if result['still_open_at_end'] else ''),
    ]

    if not result['trades']:
        lines += ['', '  No trades. The conditions never lined up on this data.', '']
        print('\n'.join(lines))
        return 0

    lines += [
        f'  Expectancy          {record["expectancy"]}R    total {record["total_r"]}R',
        f'  Win rate            {record["win_rate"]}%  ({record["wins"]}W / {record["losses"]}L)',
        f'  Profit factor       {record["profit_factor"]}   t-stat {record["t_stat"]}',
        f'  Max drawdown        {record["max_drawdown_r"]}R',
        f'  Balance             ${result["balance"]} from ${result["starting_balance"]}',
        '',
        f'  {result["verdict"]}',
        '',
        f'  costs: {result["costs"]["commission_bps"]}bp commission, '
        f'{result["costs"]["slippage_bps"]}bp slippage, '
        f'{result["costs"]["risk_pct"] * 100:g}% risk per trade',
        f'  saved: {path.name}',
    ]

    if report:
        lines += [
            '',
            f'  Learned in its own sandbox — the live rule book was not touched.',
            f'    mistakes found    {report["mistakes"]["total"]}',
        ]
        for code, count in report['mistakes']['tally'].items():
            label = mistakes_mod.TYPES[code].label if code in mistakes_mod.TYPES else code
            lines.append(f'      {count:>4}  {label}')
        book = report['rules']
        lines.append(
            f'    rules             {book["active"]} active, {book["candidate"]} candidate'
        )
        lines.append(f'    see: python -m brain runs')

    lines.append('')
    print('\n'.join(lines))
    return 0


def cmd_runs(args) -> int:
    from . import backtest as backtest_mod

    rows = backtest_mod.library()
    if args.json:
        return _out(rows, True)

    if not rows:
        print('\n  No backtests yet.  python -m brain backtest sweep-displacement-reversal BTCUSD 15\n')
        return 0

    lines = ['', f'  {len(rows)} backtests', '  ' + '─' * 72]
    for row in rows:
        record = row.get('record') or {}
        lines.append(
            f'  {row["system"]:<19} {row["symbol"]:<8} {row["timeframe"]:<4} '
            f'{row.get("trades", 0):>5} trades  {record.get("expectancy") or 0:>7}R each  '
            f'{"learned" if row.get("learned") else ""}'
        )
        lines.append(f'    {row["id"]}   {row.get("verdict", "")}')
    lines.append('')
    print('\n'.join(lines))
    return 0


def cmd_compare(args) -> int:
    """Replay every system over one series and learn from the merged record."""
    from . import backtest as backtest_mod, systems as systems_mod

    names = args.systems or list(systems_mod.SYSTEMS)
    run_ids = []

    print(f'\n  Comparing {len(names)} systems on {args.symbol} {args.interval}')
    print('  ' + '─' * 66)

    for name in names:
        result = backtest_mod.run(name, args.symbol, args.interval)
        backtest_mod.save(result)
        run_ids.append(result['id'])
        record = result['record']
        print(
            f'  {name:<19} {result["trades"]:>6} trades   '
            f'{record["expectancy"] if record["n"] else 0:>7}R each   '
            f'{record["win_rate"] if record["n"] else 0:>5}% won'
        )

    merged = backtest_mod.combine(run_ids, name=f'compare-{args.symbol}-{args.interval}'.lower())
    report = backtest_mod.learn(merged)

    print()
    print(f'  Merged into one record: {report["trades"]} trades')
    print(f'  {report["verdict"]}')

    rules_found = [r for r in backtest_mod.learned_rules(merged) if r['state'] == 'active']
    cohort_rules = [r for r in rules_found if r['code'].startswith('losing_')]

    if cohort_rules:
        print()
        print('  What only the comparison could show:')
        for rule in sorted(cohort_rules, key=lambda r: -abs(r['effect_r']))[:6]:
            print(f'    • {rule["text"]}')
            print(f'      [{rule["sample"]} trades, {rule["effect_r"]:+.2f}R, p={rule["p_value"]:g}]')
    else:
        print()
        print('  No system separated from the others by enough to call it. That is a')
        print('  finding too — they are all losing in much the same way.')

    print(f'\n  {len(rules_found)} active rules total.  python -m brain runs\n')
    return 0


def cmd_parity(args) -> int:
    """Prove the Python indicators still agree with market.js."""
    from .parity import check

    result = check()

    if args.json:
        return _out(result, True)

    if not result['ran']:
        print(f'\n  Could not run: {result["error"]}\n')
        return 1

    lines = ['', '  Python indicators vs market.js', '  ' + '─' * 58]
    for row in result['fields']:
        mark = 'ok' if row['ok'] else 'MISMATCH'
        lines.append(f'  {row["field"]:<8} worst relative difference {row["worst"]:.2e}   {mark}')
    lines += ['', f'  {result["summary"]}', '']
    print('\n'.join(lines))
    return 0 if result['ok'] else 1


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

    # -- history ------------------------------------------------------------

    data = sub.add_parser('data', help='download and cache historical candles')
    data.add_argument('symbol')
    data.add_argument('interval', nargs='?', default='15')
    data.add_argument('--years', type=float, default=3.0, help='how far back to ask for (default 3)')
    data.set_defaults(func=cmd_data)

    sub.add_parser('library', help='what is in the candle store').set_defaults(func=cmd_library)

    store_cmd = sub.add_parser('store', help='where candles are kept (disk or Mongo)')
    store_cmd.add_argument('--migrate', action='store_true', help='copy local candle files into Mongo')
    store_cmd.add_argument('--json', action='store_true')
    store_cmd.set_defaults(func=cmd_store)
    sub.add_parser('systems', help='strategies that can be replayed').set_defaults(func=cmd_systems)
    sub.add_parser('runs', help='past backtests').set_defaults(func=cmd_runs)
    sub.add_parser('parity', help='prove the Python indicators match market.js').set_defaults(func=cmd_parity)

    back = sub.add_parser('backtest', help='replay a system over cached candles')
    back.add_argument('system')
    back.add_argument('symbol')
    back.add_argument('interval', nargs='?', default='15')
    back.add_argument('--commission', type=float, default=None, help='basis points per side')
    back.add_argument('--slippage', type=float, default=None, help='basis points, against you')
    back.add_argument('--risk', type=float, default=None, help='fraction of balance per trade')
    back.add_argument(
        '--no-learn',
        action='store_true',
        help='just replay; do not run a learning cycle over the result',
    )
    back.set_defaults(func=cmd_backtest)

    compare = sub.add_parser('compare', help='replay every system on one series and rank them')
    compare.add_argument('symbol')
    compare.add_argument('interval', nargs='?', default='15')
    compare.add_argument('--systems', nargs='*', help='defaults to all of them')
    compare.set_defaults(func=cmd_compare)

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
