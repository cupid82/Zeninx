"""
The self-test.

    python -m brain selftest

A learning system that is wrong is worse than one that does not exist: it is
wrong with evidence attached, and it changes how real money would be risked. So
the arithmetic is tested against cases where the answer is known by hand, and
the permutation machinery is tested against data built to contain a signal and
data built to contain none.

Pure `unittest`, no fixtures directory, no network, no clock dependence. Every
test builds its own world in a temporary directory and tears it down.
"""

from __future__ import annotations

import json
import math
import random
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import backtest as backtest_mod
from . import brief as brief_mod
from . import candles as candles_mod
from . import dials as dials_mod
from . import config, journal, mistakes as mistakes_mod, patterns, permutation, reflect
from . import retrieval, rules as rules_mod, scoreboard, stats, store as store_mod
from . import strategies as strategies_mod
from . import systems as systems_mod
from .indicators import Indicators
from .jsonstore import StoreError, read_json, write_json
from .models import Trade, stable_id


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


BASE = datetime(2026, 5, 1, tzinfo=timezone.utc)


def at(day: int, hour: int = 10) -> str:
    """
    A timestamp `day` days out from a fixed base.

    Tests that are not about timing space their trades days apart, so the
    burst and revenge detectors — which are about timing — stay quiet and each
    test measures only the thing it names.
    """
    return (BASE + timedelta(days=day, hours=hour)).isoformat().replace('+00:00', 'Z')


def make_trade(
    tid: str,
    r: float = 1.0,
    symbol: str = 'XAUUSD',
    setup: str = 'test-setup',
    mfe: float | None = None,
    mae: float | None = None,
    exit_reason: str = 'target',
    followed_rules: bool = True,
    target: float | None = 4500.0,
    planned_rr: float | None = 2.0,
    opened: str = '2026-08-01T10:00:00Z',
    closed: str = '2026-08-01T12:00:00Z',
    direction: str = 'long',
    timeframe: str = '15m',
) -> Trade:
    """A trade with sane defaults; override only what the test is about."""
    return Trade(
        id=tid,
        symbol=symbol,
        timeframe=timeframe,
        direction=direction,
        setup_tag=setup,
        opened_at=opened,
        closed_at=closed,
        entry_price=4400.0,
        exit_price=4400.0 + r * 20,
        stop_price=4380.0,
        target_price=target,
        r_multiple=r,
        pnl_currency=r * 20,
        risk_currency=20.0,
        planned_rr=planned_rr,
        exit_reason=exit_reason,
        followed_rules=followed_rules,
        mae=mae if mae is not None else (-0.3 if r > 0 else -1.0),
        mfe=mfe if mfe is not None else (max(r, 0.2)),
    )


def trending_candles(n: int = 400, run: int = 20, seed: int = 7) -> list[dict]:
    """
    A price series with real momentum: long runs in one direction.

    Deliberately autocorrelated, so a momentum strategy has something genuine to
    find and the permutation test has something genuine to destroy.
    """
    rng = random.Random(seed)
    price = 100.0
    bars = []

    for i in range(n):
        drift = 0.004 if (i // run) % 2 == 0 else -0.004
        step = drift + rng.gauss(0, 0.001)

        open_price = price
        close_price = price * math.exp(step)
        high = max(open_price, close_price) * (1 + abs(rng.gauss(0, 0.0006)))
        low = min(open_price, close_price) * (1 - abs(rng.gauss(0, 0.0006)))

        bars.append(
            {'time': 1_700_000_000_000 + i * 900_000, 'open': open_price,
             'high': high, 'low': low, 'close': close_price, 'volume': 10.0}
        )
        price = close_price

    return bars


class TempRoot(unittest.TestCase):
    """
    Points the whole package at a scratch directory for the duration.

    That includes the candle store. `store.URI` is read from the environment at
    import, so on a machine with MONGODB_URI set every one of these tests would
    otherwise reach a live Atlas cluster — writing synthetic TESTUSD series into
    the user's real database, and failing anyway because the fixtures write
    candles to disk. A test suite that needs the internet to pass is not a test
    suite, so the store is forced to disk here and restored afterwards.
    """

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        root = Path(self._dir.name)

        self._saved = config.PATHS
        config.PATHS = config.Paths(
            root=root,
            account=root / 'paper-account.json',
            memory=root / 'qwen-memory.json',
            brain_dir=root / 'brain-data',
        )
        config.PATHS.ensure()
        self.root = root

        self._saved_store = (store_mod.URI, store_mod._client, store_mod._failed)
        store_mod.URI = ''
        store_mod._client = None
        store_mod._failed = ''

    def tearDown(self):
        config.PATHS = self._saved
        store_mod.URI, store_mod._client, store_mod._failed = self._saved_store
        self._dir.cleanup()

    def write_account(self, trades: list[dict], balance: float = 2000.0) -> None:
        write_json(
            config.PATHS.account,
            {
                'version': 1,
                'config': {'startingBalance': 2000, 'riskPct': 0.01},
                'balance': balance,
                'openedAt': '2026-08-01T00:00:00Z',
                'positions': [],
                'orders': [],
                'journal': trades,
                'archives': [],
            },
        )

    @staticmethod
    def row(tid: str, r: float, **kwargs) -> dict:
        trade = make_trade(tid, r, **kwargs)
        data = trade.to_dict()
        data['datetime_utc'] = data.pop('opened_at')
        data['closed_utc'] = data.pop('closed_at')
        return data


# ---------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------


class TestStats(unittest.TestCase):
    def test_empty_is_not_an_error(self):
        summary = stats.summarise([])
        self.assertEqual(summary.n, 0)
        self.assertIsNone(summary.expectancy)
        self.assertEqual(summary.total_r, 0.0)

    def test_worked_example(self):
        # 3 wins at +2R, 2 losses at -1R: total +4R over 5, expectancy +0.8R
        summary = stats.summarise([2, 2, 2, -1, -1])
        self.assertEqual(summary.n, 5)
        self.assertEqual(summary.total_r, 4.0)
        self.assertAlmostEqual(summary.expectancy, 0.8, places=3)
        self.assertEqual(summary.wins, 3)
        self.assertEqual(summary.losses, 2)
        self.assertEqual(summary.win_rate, 60.0)
        self.assertAlmostEqual(summary.profit_factor, 3.0, places=2)

    def test_profit_factor_is_none_not_infinity(self):
        self.assertIsNone(stats.summarise([1, 2, 3]).profit_factor)

    def test_max_drawdown_by_hand(self):
        # running: 1, 0, -2, 1  -> peak 1, trough -2, drawdown 3
        self.assertAlmostEqual(stats.max_drawdown([1, -1, -2, 3]), 3.0, places=6)

    def test_max_drawdown_of_a_pure_uptrend_is_zero(self):
        self.assertEqual(stats.max_drawdown([1, 1, 1]), 0.0)

    def test_drawdown_depends_on_order(self):
        # Same trades, same total, different worst moment.
        interleaved = stats.max_drawdown([1, -1, 1, -1])   # peak 1, trough 0
        clustered = stats.max_drawdown([1, 1, -1, -1])     # peak 2, trough 0
        self.assertEqual(interleaved, 1.0)
        self.assertEqual(clustered, 2.0)

    def test_a_loss_at_the_very_start_is_still_a_drawdown(self):
        # Equity opens at zero, so the first loss is an immediate new trough.
        self.assertEqual(stats.max_drawdown([-2, 1, 1, 1]), 2.0)

    def test_loss_streak(self):
        self.assertEqual(stats.longest_loss_streak([1, -1, -1, -1, 1, -1]), 3)
        self.assertEqual(stats.longest_loss_streak([1, 1]), 0)

    def test_wilson_stays_inside_the_unit_interval(self):
        low, high = stats.wilson_interval(4, 5)
        self.assertGreaterEqual(low, 0.0)
        self.assertLessEqual(high, 1.0)
        # The naive interval would exceed 1 here; that is the whole point.
        self.assertLess(high, 1.0)

    def test_wilson_narrows_with_more_data(self):
        small = stats.wilson_interval(8, 10)
        large = stats.wilson_interval(80, 100)
        self.assertLess(large[1] - large[0], small[1] - small[0])

    def test_wilson_handles_zero_trials(self):
        self.assertEqual(stats.wilson_interval(0, 0), (0.0, 0.0))

    def test_bootstrap_brackets_the_mean(self):
        values = [1.0, -1.0, 2.0, -1.0, 3.0, -1.0, 1.5, -1.0]
        low, high = stats.bootstrap_ci(values, rounds=500, seed=1)
        mean = sum(values) / len(values)
        self.assertLess(low, mean)
        self.assertGreater(high, mean)

    def test_bootstrap_declines_tiny_samples(self):
        self.assertIsNone(stats.bootstrap_ci([1.0, 2.0], seed=1))

    def test_expectancy_delta_is_safe_when_one_side_is_empty(self):
        self.assertEqual(stats.expectancy_delta([], [1.0]), 0.0)
        self.assertEqual(stats.expectancy_delta([1.0], []), 0.0)

    def test_verdict_refuses_to_call_an_edge_early(self):
        text = stats.describe_edge(stats.summarise([2.0] * 10))
        self.assertIn('too few', text)

    def test_verdict_names_a_losing_system(self):
        text = stats.describe_edge(stats.summarise([-1.0] * 25))
        self.assertIn('losing money', text)


# ---------------------------------------------------------------------------
# permutation
# ---------------------------------------------------------------------------


class TestPValue(unittest.TestCase):
    def test_never_reports_zero(self):
        p = permutation.p_value_from_null(100.0, [0.0] * 999, tail='greater')
        self.assertGreater(p, 0.0)
        self.assertAlmostEqual(p, 1 / 1000, places=6)

    def test_a_typical_value_is_not_significant(self):
        null = list(range(100))
        self.assertGreater(permutation.p_value_from_null(50, null, 'greater'), 0.4)

    def test_empty_null_means_no_evidence(self):
        self.assertEqual(permutation.p_value_from_null(1.0, [], 'greater'), 1.0)

    def test_rejects_an_unknown_tail(self):
        with self.assertRaises(ValueError):
            permutation.p_value_from_null(1.0, [1.0], tail='sideways')


class TestLabelPermutation(unittest.TestCase):
    def test_finds_a_real_difference(self):
        values = [-1.0] * 10 + [2.0] * 10
        cohort = [True] * 10 + [False] * 10

        result = permutation.label_permutation_test(values, cohort, 1000, seed=1, tail='less')
        self.assertAlmostEqual(result.observed, -3.0, places=6)
        self.assertLess(result.p_value, 0.01)
        self.assertTrue(result.significant)

    def test_finds_nothing_when_there_is_nothing(self):
        # Both halves hold the same mix, so the label carries no information.
        # The pairing matters: alternating labels over alternating values would
        # hand every winner to one side and test the opposite of what is meant.
        values = [1.0, -1.0, 1.0, -1.0] * 5
        cohort = [True, True, False, False] * 5

        result = permutation.label_permutation_test(values, cohort, 1000, seed=1, tail='less')
        self.assertAlmostEqual(result.observed, 0.0, places=6)
        self.assertFalse(result.significant)
        self.assertGreater(result.p_value, 0.05)

    def test_a_cohort_of_everything_proves_nothing(self):
        result = permutation.label_permutation_test([1.0, 2.0], [True, True], 100, seed=1)
        self.assertEqual(result.p_value, 1.0)
        self.assertFalse(result.significant)

    def test_mismatched_lengths_are_rejected(self):
        with self.assertRaises(ValueError):
            permutation.label_permutation_test([1.0], [True, False], 10)

    def test_is_deterministic_for_a_given_seed(self):
        values = [-1.0] * 8 + [1.5] * 8
        cohort = [True] * 8 + [False] * 8
        a = permutation.label_permutation_test(values, cohort, 500, seed=42)
        b = permutation.label_permutation_test(values, cohort, 500, seed=42)
        self.assertEqual(a.p_value, b.p_value)


class TestBarPermutation(unittest.TestCase):
    def setUp(self):
        self.candles = trending_candles(120)

    def test_length_is_preserved(self):
        out = permutation.permute_bars(self.candles, seed=1)
        self.assertEqual(len(out), len(self.candles))

    def test_every_bar_is_a_valid_bar(self):
        out = permutation.permute_bars(self.candles, seed=3)
        for i, bar in enumerate(out):
            self.assertGreaterEqual(bar['high'], max(bar['open'], bar['close']), f'bar {i}')
            self.assertLessEqual(bar['low'], min(bar['open'], bar['close']), f'bar {i}')
            self.assertGreater(bar['low'], 0, f'bar {i}')

    def test_the_warm_up_prefix_is_left_alone(self):
        out = permutation.permute_bars(self.candles, start_index=30, seed=5)
        for original, rebuilt in zip(self.candles[:31], out[:31]):
            self.assertEqual(original['close'], rebuilt['close'])

    def test_total_drift_survives_the_shuffle(self):
        """
        Sum of log returns is a permutation invariant.

        Both the gap stream and the body stream are shuffled, and a shuffle
        preserves a sum — so first-to-last return must come out identical. If
        this ever fails, the reconstruction has introduced or destroyed drift
        and every p-value from a return-based metric is wrong.
        """
        out = permutation.permute_bars(self.candles, seed=11)
        original = math.log(self.candles[-1]['close'] / self.candles[0]['close'])
        shuffled = math.log(out[-1]['close'] / out[0]['close'])
        self.assertAlmostEqual(original, shuffled, places=9)

    def test_the_order_is_actually_destroyed(self):
        out = permutation.permute_bars(self.candles, seed=13)
        same = sum(
            1 for a, b in zip(self.candles[1:], out[1:]) if abs(a['close'] - b['close']) < 1e-9
        )
        self.assertLess(same, len(self.candles) // 4)

    def test_unknown_keys_ride_along(self):
        out = permutation.permute_bars(self.candles, seed=1)
        self.assertIn('volume', out[-1])
        self.assertIn('time', out[-1])

    def test_same_seed_same_series(self):
        a = permutation.permute_bars(self.candles, seed=99)
        b = permutation.permute_bars(self.candles, seed=99)
        self.assertEqual([bar['close'] for bar in a], [bar['close'] for bar in b])

    def test_different_seed_different_series(self):
        a = permutation.permute_bars(self.candles, seed=1)
        b = permutation.permute_bars(self.candles, seed=2)
        self.assertNotEqual([bar['close'] for bar in a], [bar['close'] for bar in b])

    def test_rejects_too_few_candles(self):
        with self.assertRaises(ValueError):
            permutation.permute_bars(self.candles[:2], seed=1)

    def test_rejects_a_non_positive_price(self):
        broken = [dict(bar) for bar in self.candles[:10]]
        broken[3]['low'] = 0.0
        with self.assertRaises(ValueError):
            permutation.permute_bars(broken, seed=1)

    def test_rejects_an_out_of_range_start_index(self):
        with self.assertRaises(ValueError):
            permutation.permute_bars(self.candles, start_index=len(self.candles), seed=1)


class TestStrategyPermutation(unittest.TestCase):
    """The end-to-end MCPT: a real edge should pass, a fake one should not."""

    @staticmethod
    def momentum(candles) -> float:
        """Yesterday's direction predicts today's. Needs the real order."""
        total = 0.0
        previous = 0.0
        for bar in candles:
            step = math.log(bar['close'] / bar['open'])
            if previous > 0:
                total += step
            elif previous < 0:
                total -= step
            previous = step
        return total

    @staticmethod
    def buy_and_hold(candles) -> float:
        """Owns the drift and nothing else — a permutation invariant."""
        return math.log(candles[-1]['close'] / candles[0]['close'])

    def test_a_genuine_edge_beats_the_shuffles(self):
        candles = trending_candles(400, run=25, seed=3)
        result = permutation.strategy_permutation_test(
            candles, self.momentum, n_permutations=100, seed=1
        )
        self.assertTrue(result.significant, result.describe())
        self.assertLess(result.p_value, 0.05)

    def test_buying_and_holding_shows_no_edge(self):
        """
        It makes money on a rising series and still fails, correctly.

        This is the test that proves the method does what it claims: profit is
        not evidence. Buy-and-hold scores exactly the same on every shuffled
        market, so it has demonstrated no skill at all, and the p-value says so.
        """
        candles = trending_candles(300, run=300, seed=4)
        result = permutation.strategy_permutation_test(
            candles, self.buy_and_hold, n_permutations=50, seed=1
        )
        self.assertGreater(self.buy_and_hold(candles), 0)
        self.assertFalse(result.significant)


# ---------------------------------------------------------------------------
# storage
# ---------------------------------------------------------------------------


class TestJsonStore(TempRoot):
    def test_missing_file_returns_the_default(self):
        self.assertEqual(read_json(self.root / 'nope.json', default={'a': 1}), {'a': 1})

    def test_round_trip(self):
        path = self.root / 'x.json'
        write_json(path, {'hello': 'wörld — ok'})
        self.assertEqual(read_json(path)['hello'], 'wörld — ok')

    def test_unicode_is_not_escaped_on_disk(self):
        path = self.root / 'u.json'
        write_json(path, {'text': 'stopped out — again'})
        self.assertIn('—', path.read_text(encoding='utf-8'))

    def test_corrupt_json_raises_rather_than_silently_resetting(self):
        path = self.root / 'bad.json'
        path.write_text('{not json', encoding='utf-8')
        with self.assertRaises(StoreError):
            read_json(path, default={})

    def test_no_temp_files_are_left_behind(self):
        path = self.root / 'y.json'
        write_json(path, {'a': 1})
        leftovers = [p for p in self.root.iterdir() if p.name.startswith('.')]
        self.assertEqual(leftovers, [])


# ---------------------------------------------------------------------------
# journal
# ---------------------------------------------------------------------------


class TestJournal(TempRoot):
    def test_no_account_file_is_not_an_error(self):
        self.assertEqual(journal.load_trades(), [])

    def test_reads_and_orders_by_close_time(self):
        self.write_account([
            self.row('t2', 1.0, closed='2026-08-02T10:00:00Z'),
            self.row('t1', -1.0, closed='2026-08-01T10:00:00Z'),
        ])
        self.assertEqual([t.id for t in journal.load_trades()], ['t1', 't2'])

    def test_includes_archived_runs(self):
        write_json(config.PATHS.account, {
            'balance': 2000, 'positions': [], 'orders': [],
            'journal': [self.row('t2', 1.0)],
            'archives': [{'journal': [self.row('t1', -1.0)]}],
        })
        self.assertEqual({t.id for t in journal.load_trades()}, {'t1', 't2'})

    def test_rebuilds_r_from_currency_when_absent(self):
        row = self.row('t1', 0.0)
        row.pop('r_multiple')
        row['pnl_currency'] = 40.0
        row['risk_currency'] = 20.0
        self.write_account([row])
        self.assertAlmostEqual(journal.load_trades()[0].r_multiple, 2.0, places=6)

    def test_skips_a_row_that_cannot_be_expressed_in_r(self):
        row = self.row('t1', 0.0)
        row.pop('r_multiple')
        row['risk_currency'] = 0
        self.write_account([row])
        self.assertEqual(journal.load_trades(), [])

    def test_skips_rows_with_no_id(self):
        row = self.row('t1', 1.0)
        row['id'] = ''
        self.write_account([row])
        self.assertEqual(journal.load_trades(), [])

    def test_absent_followed_rules_is_treated_as_followed(self):
        row = self.row('t1', 1.0)
        row.pop('followed_rules')
        self.write_account([row])
        self.assertTrue(journal.load_trades()[0].followed_rules)

    def test_survives_junk_in_the_journal(self):
        self.write_account([self.row('t1', 1.0)])
        raw = json.loads(config.PATHS.account.read_text(encoding='utf-8'))
        raw['journal'].append('not a dict')
        config.PATHS.account.write_text(json.dumps(raw), encoding='utf-8')
        self.assertEqual(len(journal.load_trades()), 1)

    def test_account_snapshot(self):
        self.write_account([self.row('t1', 1.0)], balance=2120.0)
        snapshot = journal.account_snapshot()
        self.assertEqual(snapshot['balance'], 2120.0)
        self.assertEqual(snapshot['closed_trades'], 1)

    def test_grouping(self):
        trades = [make_trade('t1', 1, symbol='XAUUSD'), make_trade('t2', 1, symbol='BTCUSD')]
        self.assertEqual(set(journal.by_symbol(trades)), {'XAUUSD', 'BTCUSD'})


# ---------------------------------------------------------------------------
# mistakes
# ---------------------------------------------------------------------------


class TestMistakes(unittest.TestCase):
    def test_broke_rules(self):
        found = mistakes_mod.detect([make_trade('t1', -1, followed_rules=False)])
        self.assertIn('broke_rules', {m.code for m in found})

    def test_gave_back_winner_and_costs_what_it_gave(self):
        found = mistakes_mod.detect([make_trade('t1', -1.0, mfe=2.0, exit_reason='stop')])
        gave = [m for m in found if m.code == 'gave_back_winner']
        self.assertEqual(len(gave), 1)
        self.assertAlmostEqual(gave[0].cost_r, 3.0, places=3)

    def test_a_winner_is_not_a_given_back_winner(self):
        found = mistakes_mod.detect([make_trade('t1', 2.0, mfe=2.5)])
        self.assertNotIn('gave_back_winner', {m.code for m in found})

    def test_stop_too_tight_only_when_the_stop_closed_it(self):
        stopped = mistakes_mod.detect([make_trade('t1', -1.0, mfe=1.4, exit_reason='stop')])
        manual = mistakes_mod.detect([make_trade('t2', -1.0, mfe=1.4, exit_reason='model')])
        self.assertIn('stop_too_tight', {m.code for m in stopped})
        self.assertNotIn('stop_too_tight', {m.code for m in manual})

    def test_no_target(self):
        found = mistakes_mod.detect([make_trade('t1', 1.0, target=None)])
        self.assertIn('no_target', {m.code for m in found})

    def test_poor_rr(self):
        found = mistakes_mod.detect([make_trade('t1', 1.0, planned_rr=0.6)])
        self.assertIn('poor_rr', {m.code for m in found})

    def test_poor_rr_ignores_a_missing_plan(self):
        found = mistakes_mod.detect([make_trade('t1', 1.0, planned_rr=None)])
        self.assertNotIn('poor_rr', {m.code for m in found})

    def test_near_miss_win(self):
        found = mistakes_mod.detect([make_trade('t1', 1.5, mae=-0.95)])
        self.assertIn('near_miss_win', {m.code for m in found})

    def test_revenge_entry_inside_the_window(self):
        trades = [
            make_trade('t1', -1.0, opened='2026-08-01T09:00:00Z', closed='2026-08-01T10:00:00Z'),
            make_trade('t2', -1.0, opened='2026-08-01T10:10:00Z', closed='2026-08-01T11:00:00Z'),
        ]
        found = mistakes_mod.detect(trades)
        self.assertEqual({m.trade_id for m in found if m.code == 'revenge_entry'}, {'t2'})

    def test_no_revenge_entry_outside_the_window(self):
        trades = [
            make_trade('t1', -1.0, opened='2026-08-01T09:00:00Z', closed='2026-08-01T10:00:00Z'),
            make_trade('t2', -1.0, opened='2026-08-01T14:00:00Z', closed='2026-08-01T15:00:00Z'),
        ]
        found = mistakes_mod.detect(trades)
        self.assertEqual([m for m in found if m.code == 'revenge_entry'], [])

    def test_overtrading_flags_a_losing_burst(self):
        trades = [
            make_trade(f't{i}', -1.0,
                       opened=f'2026-08-01T10:{i * 10:02d}:00Z',
                       closed=f'2026-08-01T12:{i * 10:02d}:00Z')
            for i in range(3)
        ]
        found = mistakes_mod.detect(trades)
        self.assertEqual(len({m.trade_id for m in found if m.code == 'overtrading'}), 3)

    def test_a_profitable_burst_is_not_overtrading(self):
        trades = [
            make_trade(f't{i}', 2.0,
                       opened=f'2026-08-01T10:{i * 10:02d}:00Z',
                       closed=f'2026-08-01T12:{i * 10:02d}:00Z')
            for i in range(3)
        ]
        found = mistakes_mod.detect(trades)
        self.assertEqual([m for m in found if m.code == 'overtrading'], [])

    def test_a_clean_trade_is_flagged_for_nothing(self):
        clean = make_trade('t1', 2.0, mfe=2.2, mae=-0.2, planned_rr=2.0)
        self.assertEqual(mistakes_mod.detect([clean]), [])

    def test_tally_sorts_by_cost(self):
        trades = [
            make_trade('t1', -1.0, mfe=3.0, exit_reason='stop'),
            make_trade('t2', 1.0, target=None),
        ]
        tally = mistakes_mod.tally(mistakes_mod.detect(trades))
        self.assertEqual(next(iter(tally)), 'gave_back_winner')

    def test_every_type_has_a_usable_prescription(self):
        for code, spec in mistakes_mod.TYPES.items():
            text = spec.prescription.format(scope='on XAUUSD', n=7, threshold='1.5')
            self.assertNotIn('{', text, f'{code} left a placeholder unfilled')
            self.assertGreater(len(text), 20)


# ---------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------


class TestRules(TempRoot):
    @staticmethod
    def _gave_back(prefix: str, count: int, first_day: int) -> list[Trade]:
        return [
            make_trade(f'{prefix}{i}', -1.0, mfe=2.0, exit_reason='stop', mae=-1.0,
                       opened=at(first_day + i), closed=at(first_day + i, 12))
            for i in range(count)
        ]

    @staticmethod
    def _clean(prefix: str, count: int, first_day: int, r: float = 1.5) -> list[Trade]:
        """Trades no detector fires on, at whatever result is wanted."""
        return [
            make_trade(f'{prefix}{i}', r, mfe=max(r, 0.1) + 0.1, mae=-0.2,
                       exit_reason='target' if r > 0 else 'stop',
                       opened=at(first_day + i), closed=at(first_day + i, 12))
            for i in range(count)
        ]

    def _mixed_book(self) -> list[Trade]:
        """Ten trades that gave back a winner, ten clean ones that worked."""
        return self._gave_back('b', 10, 0) + self._clean('g', 10, 100)

    def test_scoring_finds_the_gap(self):
        trades = self._mixed_book()
        scored = rules_mod.score_cohort(trades, {f'b{i}' for i in range(10)}, seed=1)
        self.assertAlmostEqual(scored['effect_r'], 2.5, places=3)
        self.assertLess(scored['p_value'], 0.01)
        self.assertTrue(scored['significant'])

    def test_scoring_an_empty_cohort_claims_nothing(self):
        scored = rules_mod.score_cohort(self._mixed_book(), set(), seed=1)
        self.assertEqual(scored['effect_r'], 0.0)
        self.assertEqual(scored['p_value'], 1.0)

    def test_a_real_pattern_becomes_a_candidate(self):
        trades = self._mixed_book()
        found = mistakes_mod.detect(trades)
        proposals = rules_mod.propose_from_mistakes(trades, found, seed=1)
        self.assertTrue(any(p.code == 'gave_back_winner' for p in proposals))

    def test_too_little_evidence_proposes_nothing(self):
        trades = [make_trade('b0', -1.0, mfe=2.0, exit_reason='stop'),
                  make_trade('g0', 1.5)]
        found = mistakes_mod.detect(trades)
        self.assertEqual(rules_mod.propose_from_mistakes(trades, found, seed=1), [])

    def test_a_losing_setup_is_proposed(self):
        trades = (
            [make_trade(f'l{i}', -1.0, setup='breakout-fade',
                        opened=at(i), closed=at(i, 12)) for i in range(8)]
            + [make_trade(f'w{i}', 1.5, setup='pullback',
                          opened=at(100 + i), closed=at(100 + i, 12)) for i in range(8)]
        )
        proposals = rules_mod.propose_from_cohorts(trades, seed=1)
        codes = {(p.code, p.scope_value) for p in proposals}
        self.assertIn(('losing_setup', 'breakout-fade'), codes)

    def test_rule_text_reads_as_english(self):
        """A rule the model cannot parse is a rule it cannot follow."""
        trades = (
            [make_trade(f'l{i}', -1.0, setup='breakout-fade', symbol='BTCUSD',
                        opened=at(i), closed=at(i, 12)) for i in range(8)]
            + [make_trade(f'w{i}', 1.5, setup='pullback', symbol='XAUUSD',
                          opened=at(100 + i), closed=at(100 + i, 12)) for i in range(8)]
        )
        for proposal in rules_mod.propose_from_cohorts(trades, seed=1):
            self.assertNotIn('taking on ', proposal.text, proposal.text)
            self.assertNotIn('{', proposal.text)
            self.assertTrue(proposal.text[0].isupper(), proposal.text)

    def test_a_merely_weaker_but_profitable_setup_is_not_banned(self):
        trades = (
            [make_trade(f'l{i}', 0.2, setup='slow') for i in range(8)]
            + [make_trade(f'w{i}', 3.0, setup='fast') for i in range(8)]
        )
        proposals = rules_mod.propose_from_cohorts(trades, seed=1)
        self.assertNotIn('slow', {p.scope_value for p in proposals})

    def _promoted_book(self, trades: list[Trade]):
        found = mistakes_mod.detect(trades)
        proposals = rules_mod.propose_from_mistakes(trades, found, seed=1)
        return rules_mod.reconcile([], proposals, trades, found, seed=1)

    def test_promotion_needs_enough_evidence(self):
        trades = self._mixed_book()
        book, changes = self._promoted_book(trades)

        promoted = [r for r in book if r.state == 'active']
        self.assertTrue(promoted)
        for rule in promoted:
            self.assertGreaterEqual(rule.sample, config.PROMOTE_AFTER)
            self.assertLessEqual(rule.p_value, config.MAX_P_VALUE)
        self.assertTrue(changes['promoted'])

    def test_promotion_freezes_a_baseline(self):
        book, _ = self._promoted_book(self._mixed_book())
        rule = next(r for r in book if r.state == 'active')
        self.assertEqual(rule.baseline_sample, rule.sample)
        self.assertEqual(rule.baseline_effect_r, rule.effect_r)

    def test_ids_are_stable_so_evidence_accumulates(self):
        trades = self._mixed_book()
        first = rules_mod.propose_from_mistakes(trades, mistakes_mod.detect(trades), seed=1)
        second = rules_mod.propose_from_mistakes(trades, mistakes_mod.detect(trades), seed=1)
        self.assertEqual([r.id for r in first], [r.id for r in second])

    def test_running_twice_does_not_duplicate_the_book(self):
        trades = self._mixed_book()
        found = mistakes_mod.detect(trades)
        proposals = rules_mod.propose_from_mistakes(trades, found, seed=1)

        book, _ = rules_mod.reconcile([], proposals, trades, found, seed=1)
        again, _ = rules_mod.reconcile(book, proposals, trades, found, seed=1)

        self.assertEqual(len(book), len(again))
        self.assertEqual(len({r.id for r in again}), len(again))

    def test_an_active_rule_whose_edge_vanishes_is_retired(self):
        """
        The mistake keeps happening, but it stops explaining anything.

        Everything else in the book has got just as bad, so the gap the rule was
        built on closes. That is the moment a rule has to come out of the prompt,
        and it is measured, not guessed.
        """
        trades = self._mixed_book()
        book, _ = self._promoted_book(trades)

        rule = next(r for r in book if r.state == 'active' and r.code == 'gave_back_winner')
        self.assertEqual(rule.baseline_sample, 10)

        later = (
            trades
            + self._gave_back('b2', 10, 200)      # the mistake doubles
            + self._clean('x', 45, 300, r=-1.5)   # and so does everything else
        )
        later_found = mistakes_mod.detect(later)
        later_proposals = rules_mod.propose_from_mistakes(later, later_found, seed=1)
        _, changes = rules_mod.reconcile(book, later_proposals, later, later_found, seed=1)

        self.assertIn(rule.id, changes['retired'])
        self.assertEqual(rule.state, 'retired')
        self.assertIn('no longer supported', rule.retired_reason)

    def test_a_working_rule_is_not_retired_for_going_quiet(self):
        """
        The trap this guards against.

        A rule that works stops the mistake happening, so its cohort stops
        growing. Retiring on "no new evidence" would delete exactly the rules
        that are doing their job.
        """
        trades = self._mixed_book()
        book, _ = self._promoted_book(trades)
        rule = next(r for r in book if r.state == 'active')

        # Twenty more trades and not one repeat of the mistake.
        later = trades + self._clean('c', 20, 400)
        later_found = mistakes_mod.detect(later)
        later_proposals = rules_mod.propose_from_mistakes(later, later_found, seed=1)
        _, changes = rules_mod.reconcile(book, later_proposals, later, later_found, seed=1)

        self.assertNotIn(rule.id, changes['retired'])
        self.assertEqual(rule.state, 'active')

    def test_the_book_survives_a_round_trip_to_disk(self):
        trades = self._mixed_book()
        book, _ = self._promoted_book(trades)

        rules_mod.save_rulebook(book)
        reloaded = rules_mod.load_rulebook()

        self.assertEqual(len(reloaded), len(book))
        self.assertEqual({r.id for r in reloaded}, {r.id for r in book})
        self.assertEqual(
            {r.id for r in rules_mod.active_rules(reloaded)},
            {r.id for r in rules_mod.active_rules(book)},
        )

    def test_stable_id_is_a_pure_function(self):
        self.assertEqual(stable_id('r', 'a', 'b'), stable_id('r', 'a', 'b'))
        self.assertNotEqual(stable_id('r', 'a', 'b'), stable_id('r', 'a', 'c'))


# ---------------------------------------------------------------------------
# strategies
# ---------------------------------------------------------------------------


DOC = '''---
name: sweep-reversal
markets: [XAUUSD, BTCUSD]
timeframes: [15m]
setup_tags: [sweep-reversal, liq-grab]
tags: [reversal]
---

## Idea
Price runs the obvious stops and fails to hold.

## Entry
- Close back inside the range

## Stop
Beyond the sweep wick.
'''


class TestStrategies(TempRoot):
    def _write(self, text: str = DOC, name: str = 'sweep.md') -> Path:
        path = config.PATHS.strategies_dir / name
        path.write_text(text, encoding='utf-8')
        return path

    def test_frontmatter_and_sections(self):
        strategy = strategies_mod.parse_strategy(self._write())
        self.assertEqual(strategy.name, 'sweep-reversal')
        self.assertEqual(strategy.markets, ['XAUUSD', 'BTCUSD'])
        self.assertEqual(strategy.setup_tags, ['sweep-reversal', 'liq-grab'])
        self.assertIn('idea', strategy.sections)
        self.assertIn('stop', strategy.sections)
        self.assertIn('stops', strategy.sections['idea'])

    def test_a_document_with_no_frontmatter_still_parses(self):
        strategy = strategies_mod.parse_strategy(self._write('## Idea\nSomething.\n', 'plain.md'))
        self.assertEqual(strategy.name, 'plain')
        self.assertEqual(strategy.setup_tags, ['plain'])

    def test_matching_is_forgiving_about_spelling(self):
        strategy = strategies_mod.parse_strategy(self._write())
        for tag in ('sweep-reversal', 'Sweep Reversal', 'sweepreversal', 'sweep-reversal-gold'):
            self.assertTrue(
                strategies_mod.matches(strategy, make_trade('t1', 1, setup=tag)),
                f'should match {tag!r}',
            )

    def test_matching_does_not_overreach(self):
        strategy = strategies_mod.parse_strategy(self._write())
        self.assertFalse(strategies_mod.matches(strategy, make_trade('t1', 1, setup='breakout')))

    def test_an_empty_setup_tag_matches_nothing(self):
        strategy = strategies_mod.parse_strategy(self._write())
        self.assertFalse(strategies_mod.matches(strategy, make_trade('t1', 1, setup='')))

    def test_evaluation_attaches_the_right_trades(self):
        strategy = strategies_mod.parse_strategy(self._write())
        trades = [
            make_trade('t1', 2.0, setup='sweep-reversal'),
            make_trade('t2', -1.0, setup='liq-grab'),
            make_trade('t3', 5.0, setup='something-else'),
        ]
        verdict = strategies_mod.evaluate(strategy, trades)
        self.assertEqual(verdict['trades'], 2)
        self.assertAlmostEqual(verdict['total_r'], 1.0, places=3)
        self.assertNotIn('t3', verdict['trade_ids'])

    def test_orphan_setup_tags_are_reported(self):
        self._write()
        docs = strategies_mod.load_strategies()
        trades = [make_trade('t1', 1.0, setup='undocumented-thing')]
        self.assertEqual(strategies_mod.unmatched_setups(docs, trades), {'undocumented-thing': 1})

    def test_scaffold_writes_a_parseable_document(self):
        path = strategies_mod.scaffold('My New Idea')
        self.assertTrue(path.exists())
        strategy = strategies_mod.parse_strategy(path)
        self.assertEqual(strategy.name, 'my-new-idea')
        self.assertIn('entry', strategy.sections)

    def test_scaffold_refuses_to_overwrite(self):
        strategies_mod.scaffold('dup')
        with self.assertRaises(FileExistsError):
            strategies_mod.scaffold('dup')

    def test_index_is_written(self):
        self._write()
        strategies_mod.build_index([make_trade('t1', 1.0, setup='sweep-reversal')])
        index = read_json(config.PATHS.strategy_index)
        self.assertEqual(index['count'], 1)
        self.assertEqual(index['strategies'][0]['verdict']['trades'], 1)


# ---------------------------------------------------------------------------
# retrieval
# ---------------------------------------------------------------------------


class TestRetrieval(unittest.TestCase):
    def _index(self) -> retrieval.Index:
        index = retrieval.Index()
        index.add('a', 'XAUUSD rejected 4418 three times and failed on the fourth')
        index.add('b', 'BTCUSD momentum breaks down when ADX falls below twenty')
        index.add('c', 'Never move a stop away from entry, only towards it')
        return index

    def test_finds_the_right_document(self):
        hits = self._index().search('XAUUSD 4418 rejection')
        self.assertEqual(hits[0].id, 'a')

    def test_an_unrelated_query_returns_nothing(self):
        self.assertEqual(self._index().search('helicopter maintenance'), [])

    def test_stopwords_do_not_drive_ranking(self):
        self.assertEqual(retrieval.tokenize('the trade is on the chart'), [])

    def test_boost_can_lift_a_document(self):
        index = self._index()
        plain = index.search('stop entry')
        boosted = index.search('stop entry', boost={'c': 10.0})
        self.assertEqual(boosted[0].id, 'c')
        self.assertGreater(boosted[0].score, plain[0].score)

    def test_empty_index_is_safe(self):
        self.assertEqual(retrieval.Index().search('anything'), [])

    def test_idf_never_goes_negative(self):
        index = retrieval.Index()
        for i in range(10):
            index.add(str(i), 'sweep reversal gold')
        self.assertGreaterEqual(index._idf('sweep'), 0.0)


# ---------------------------------------------------------------------------
# brief
# ---------------------------------------------------------------------------


class TestBrief(TempRoot):
    def test_says_so_plainly_when_it_knows_nothing(self):
        text = brief_mod.render('XAUUSD', '15')
        self.assertIn('Nothing yet', text)

    def test_includes_an_active_rule(self):
        trades = [
            make_trade(f'b{i}', -1.0, mfe=2.0, exit_reason='stop', mae=-1.0) for i in range(10)
        ] + [make_trade(f'g{i}', 1.5) for i in range(10)]

        self.write_account([self._as_row(t) for t in trades])
        reflect.run_cycle(seed=1)

        text = brief_mod.render('XAUUSD', '15')
        self.assertIn('WHAT THE RECORD HAS TAUGHT YOU', text)
        self.assertIn('trades,', text)

    def test_respects_the_character_budget(self):
        trades = [
            make_trade(f'b{i}', -1.0, mfe=2.0, exit_reason='stop', mae=-1.0) for i in range(10)
        ] + [make_trade(f'g{i}', 1.5) for i in range(10)]
        self.write_account([self._as_row(t) for t in trades])
        reflect.run_cycle(seed=1)

        built = brief_mod.build('XAUUSD', '15', budget=400)
        self.assertLessEqual(built['characters'], 600)

    def test_prefixed_symbols_match_the_journal(self):
        self.write_account([self._as_row(make_trade('t1', 1.0, symbol='BTCUSD'))])
        built = brief_mod.build('CRYPTO:BTCUSD', '15')
        self.assertEqual(built['symbol'], 'BTCUSD')

    def test_a_rule_about_another_symbol_is_left_out(self):
        from .models import Rule

        rules_mod.save_rulebook([
            Rule(id='r_x', code='c', scope='symbol', scope_value='BTCUSD',
                 text='BTC only rule', state='active', effect_r=1.0, p_value=0.01, sample=10),
            Rule(id='r_y', code='c', scope='global', scope_value='',
                 text='Everywhere rule', state='active', effect_r=1.0, p_value=0.01, sample=10),
        ])
        text = brief_mod.render('XAUUSD', '15')
        self.assertNotIn('BTC only rule', text)
        self.assertIn('Everywhere rule', text)

    def test_the_same_lesson_is_not_printed_twice(self):
        from .models import Rule

        # Same finding, same trades, two scopes. Only the stronger should show.
        shared = [f't{i}' for i in range(10)]
        rules_mod.save_rulebook([
            Rule(id='r_narrow', code='gave_back_winner', scope='symbol', scope_value='XAUUSD',
                 text='NARROW version', state='active', effect_r=3.0, p_value=0.001,
                 sample=10, evidence=shared),
            Rule(id='r_broad', code='gave_back_winner', scope='global', scope_value='',
                 text='BROAD version', state='active', effect_r=1.5, p_value=0.001,
                 sample=10, evidence=shared),
        ])
        text = brief_mod.render('XAUUSD', '15')
        self.assertIn('NARROW version', text)
        self.assertNotIn('BROAD version', text)

    def test_a_different_lesson_on_the_same_trades_is_kept(self):
        """Two faults can share a trade and still need two different fixes."""
        from .models import Rule

        shared = [f't{i}' for i in range(10)]
        rules_mod.save_rulebook([
            Rule(id='r_a', code='gave_back_winner', scope='global', scope_value='',
                 text='MANAGEMENT fix', state='active', effect_r=3.0, p_value=0.001,
                 sample=10, evidence=shared),
            Rule(id='r_b', code='stop_too_tight', scope='global', scope_value='',
                 text='STOP PLACEMENT fix', state='active', effect_r=2.0, p_value=0.001,
                 sample=10, evidence=shared),
        ])
        text = brief_mod.render('XAUUSD', '15')
        self.assertIn('MANAGEMENT fix', text)
        self.assertIn('STOP PLACEMENT fix', text)

    def test_losing_rules_of_different_scopes_are_one_family(self):
        self.assertEqual(rules_mod.family('losing_symbol'), rules_mod.family('losing_direction'))
        self.assertNotEqual(rules_mod.family('losing_setup'), rules_mod.family('poor_rr'))

    def test_candidates_are_never_shown(self):
        from .models import Rule

        rules_mod.save_rulebook([
            Rule(id='r_c', code='c', scope='global', scope_value='',
                 text='Untested claim', state='candidate', effect_r=9.0, p_value=0.5, sample=3),
        ])
        self.assertNotIn('Untested claim', brief_mod.render('XAUUSD', '15'))

    @staticmethod
    def _as_row(trade: Trade) -> dict:
        data = trade.to_dict()
        data['datetime_utc'] = data.pop('opened_at')
        data['closed_utc'] = data.pop('closed_at')
        return data


# ---------------------------------------------------------------------------
# the whole cycle
# ---------------------------------------------------------------------------


class TestCycle(TempRoot):
    def test_an_empty_account_produces_an_honest_report(self):
        report = reflect.run_cycle(seed=1)
        self.assertEqual(report['trades'], 0)
        self.assertFalse(report['ready'])
        self.assertIn('Not enough closed trades', reflect.format_report(report))

    def test_a_full_cycle_writes_everything(self):
        trades = [
            make_trade(f'b{i}', -1.0, mfe=2.0, exit_reason='stop', mae=-1.0) for i in range(10)
        ] + [make_trade(f'g{i}', 1.5) for i in range(10)]
        self.write_account([TestBrief._as_row(t) for t in trades])

        report = reflect.run_cycle(seed=1)

        self.assertEqual(report['trades'], 20)
        self.assertTrue(report['ready'])
        self.assertGreater(report['rules']['active'], 0)
        self.assertTrue(config.PATHS.rulebook.exists())
        self.assertTrue(config.PATHS.mistakes.exists())
        self.assertTrue(config.PATHS.cycles.exists())

    def test_the_cycle_is_idempotent(self):
        trades = [
            make_trade(f'b{i}', -1.0, mfe=2.0, exit_reason='stop', mae=-1.0) for i in range(10)
        ] + [make_trade(f'g{i}', 1.5) for i in range(10)]
        self.write_account([TestBrief._as_row(t) for t in trades])

        first = reflect.run_cycle(seed=1)
        second = reflect.run_cycle(seed=1)

        self.assertEqual(first['rules']['active'], second['rules']['active'])
        self.assertEqual(second['changes']['proposed'], [])
        self.assertEqual(second['changes']['retired'], [])

    def test_the_account_file_is_never_written_to(self):
        """The trading record is read-only to this package. Nothing may touch it."""
        trades = [make_trade(f't{i}', 1.0) for i in range(10)]
        self.write_account([TestBrief._as_row(t) for t in trades])

        before = config.PATHS.account.read_bytes()
        reflect.run_cycle(seed=1)
        reflect.run_cycle(seed=1)
        self.assertEqual(before, config.PATHS.account.read_bytes())

    def test_the_report_renders(self):
        trades = [make_trade(f't{i}', 1.0, target=None) for i in range(10)]
        self.write_account([TestBrief._as_row(t) for t in trades])
        text = reflect.format_report(reflect.run_cycle(seed=1))
        self.assertIn('Learning cycle', text)
        self.assertIn('Rule book', text)


# ---------------------------------------------------------------------------
# the CLI
# ---------------------------------------------------------------------------


class TestCli(TempRoot):
    def _run(self, argv: list[str]) -> int:
        import io
        import contextlib

        from .cli import main

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(argv)
        self.last_output = buffer.getvalue()
        return code

    def test_every_command_exits_clean_on_an_empty_account(self):
        for argv in (
            ['reflect'], ['brief', 'XAUUSD', '15'], ['rules'], ['rules', '--all'],
            ['mistakes'], ['record'], ['strategies'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(self._run(argv), 0)

    def test_json_output_parses(self):
        self.assertEqual(self._run(['--json', 'reflect']), 0)
        self.assertIn('trades', json.loads(self.last_output))

    def test_new_scaffolds_then_refuses_to_clobber(self):
        self.assertEqual(self._run(['new', 'my idea']), 0)
        self.assertEqual(self._run(['new', 'my idea']), 1)

    def test_no_command_prints_help(self):
        self.assertEqual(self._run([]), 0)
        self.assertIn('usage', self.last_output.lower())


# ---------------------------------------------------------------------------
# indicators
# ---------------------------------------------------------------------------


def ramp(n: int, start: float = 100.0, step: float = 1.0) -> list[dict]:
    """A clean rising series. Every bar's range is ±0.5 around its close."""
    out = []
    for i in range(n):
        close = start + i * step
        out.append(
            {
                'time': 1_700_000_000_000 + i * 900_000,
                'open': close - step / 2,
                'high': close + 0.5,
                'low': close - step - 0.5,
                'close': close,
                'volume': 1.0,
            }
        )
    return out


class TestIndicators(unittest.TestCase):
    """The arithmetic, and the causality that makes a backtest mean anything."""

    def test_sma_is_the_mean_of_the_window(self):
        ind = Indicators(ramp(10))
        # closes are 100..109; the SMA(3) at index 4 covers 102, 103, 104.
        self.assertAlmostEqual(ind.sma(3)[4], 103.0)

    def test_series_are_none_until_warm(self):
        ind = Indicators(ramp(30))
        self.assertIsNone(ind.ema(20)[18])
        self.assertIsNotNone(ind.ema(20)[19])
        self.assertIsNone(ind.rsi(14)[13])
        self.assertIsNotNone(ind.rsi(14)[14])

    def test_rsi_of_an_unbroken_rise_is_one_hundred(self):
        ind = Indicators(ramp(40))
        self.assertAlmostEqual(ind.rsi(14)[-1], 100.0)

    def test_a_value_never_depends_on_a_later_bar(self):
        """
        The no-look-ahead guarantee, tested rather than trusted.

        Every series is computed twice — once over the whole history, once over
        a truncated copy — and the values at the shared indices must be
        identical. If any indicator reached forward, appending future candles
        would change an earlier value and this would fail.
        """
        full = ramp(200)
        cut = 120

        whole = Indicators(full)
        prefix = Indicators(full[:cut])

        adx_whole, pdi_whole, _ = whole.adx(14)
        adx_prefix, pdi_prefix, _ = prefix.adx(14)

        pairs = [
            (whole.ema(20), prefix.ema(20)),
            (whole.sma(50), prefix.sma(50)),
            (whole.rsi(14), prefix.rsi(14)),
            (whole.atr(14), prefix.atr(14)),
            (adx_whole, adx_prefix),
            (pdi_whole, pdi_prefix),
            (whole.donchian(20)[0], prefix.donchian(20)[0]),
        ]

        for a, b in pairs:
            for i in range(cut):
                if a[i] is None or b[i] is None:
                    self.assertEqual(a[i], b[i])
                else:
                    self.assertAlmostEqual(a[i], b[i], places=10)

    def test_swing_low_only_returns_confirmed_pivots(self):
        candles = ramp(60)
        # A clear dip at index 40, which cannot be known until 43.
        candles[40]['low'] = 1.0
        ind = Indicators(candles)

        self.assertIsNone(ind.swing_low(41, span=3))
        self.assertEqual(ind.swing_low(43, span=3), 1.0)


# ---------------------------------------------------------------------------
# the backtest engine
# ---------------------------------------------------------------------------


class TestBacktestEngine(TempRoot):
    """
    The four rules in backtest.py's docstring, each tested against a case
    built so the honest answer and the flattering answer differ.
    """

    def bars(self, rows: list[tuple]) -> list[dict]:
        """(open, high, low, close) tuples -> candles."""
        return [
            {
                'time': 1_700_000_000_000 + i * 900_000,
                'open': o,
                'high': h,
                'low': l,
                'close': c,
                'volume': 1.0,
            }
            for i, (o, h, l, c) in enumerate(rows)
        ]

    def test_the_stop_wins_a_tied_bar(self):
        """
        A bar containing both levels is booked as the loss.

        This is the single most valuable line in the engine: the optimistic
        reading of the same bar turns a losing system into a winning one, and
        nothing in an OHLC bar says which level was touched first.
        """
        position = {
            'direction': 'long',
            'entry': 100.0,
            'stop': 95.0,
            'target': 110.0,
            'distance': 5.0,
            'mae': 0.0,
            'mfe': 0.0,
        }
        # This bar's range covers the stop AND the target.
        bar = {'time': 1, 'open': 100.0, 'high': 111.0, 'low': 94.0, 'close': 105.0}

        closed = backtest_mod._mark(position, bar, slippage_bps=0.0)

        self.assertEqual(closed['reason'], 'stop')
        self.assertEqual(closed['price'], 95.0)

    def test_entry_fills_on_the_next_bar_not_the_signal_bar(self):
        signal = systems_mod.Signal('long', stop=90.0, target=120.0)
        entry_bar = {'time': 2, 'open': 101.0, 'high': 105.0, 'low': 100.0, 'close': 104.0}

        opened = backtest_mod._open(signal, entry_bar, risk_currency=100.0, slippage_bps=0.0, index=1)

        # The open of the following bar, never that bar's close and never the
        # close of the bar the signal was read from.
        self.assertEqual(opened['entry'], 101.0)

    def test_slippage_always_costs_the_trade(self):
        signal = systems_mod.Signal('long', stop=90.0, target=120.0)
        bar = {'time': 2, 'open': 100.0, 'high': 105.0, 'low': 99.0, 'close': 104.0}

        clean = backtest_mod._open(signal, bar, 100.0, slippage_bps=0.0, index=1)
        slipped = backtest_mod._open(signal, bar, 100.0, slippage_bps=50.0, index=1)
        self.assertGreater(slipped['entry'], clean['entry'])

        short = systems_mod.Signal('short', stop=110.0, target=80.0)
        short_slipped = backtest_mod._open(short, bar, 100.0, slippage_bps=50.0, index=1)
        self.assertLess(short_slipped['entry'], 100.0)

    def test_a_gap_through_the_stop_is_refused_not_invented(self):
        """The stop is on the wrong side of the fill, so there is no trade."""
        signal = systems_mod.Signal('long', stop=90.0, target=120.0)
        gapped = {'time': 2, 'open': 85.0, 'high': 88.0, 'low': 84.0, 'close': 87.0}

        self.assertIsNone(backtest_mod._open(signal, gapped, 100.0, slippage_bps=0.0, index=1))

    def test_size_comes_from_the_stop(self):
        """A wider stop buys a smaller position, never a bigger loss."""
        tight = backtest_mod._open(
            systems_mod.Signal('long', stop=99.0, target=110.0),
            {'time': 2, 'open': 100.0, 'high': 101.0, 'low': 99.5, 'close': 100.5},
            risk_currency=100.0,
            slippage_bps=0.0,
            index=1,
        )
        wide = backtest_mod._open(
            systems_mod.Signal('long', stop=90.0, target=110.0),
            {'time': 2, 'open': 100.0, 'high': 101.0, 'low': 99.5, 'close': 100.5},
            risk_currency=100.0,
            slippage_bps=0.0,
            index=1,
        )

        self.assertAlmostEqual(tight['size'], 100.0)
        self.assertAlmostEqual(wide['size'], 10.0)
        # Same risk either way — that is the point of sizing from the stop.
        self.assertAlmostEqual(tight['size'] * 1.0, wide['size'] * 10.0)

    def test_mae_and_mfe_are_recorded_in_r(self):
        """mistakes.py reads these; without them its detectors are blind."""
        position = {
            'direction': 'long',
            'entry': 100.0,
            'stop': 90.0,
            'target': 200.0,
            'distance': 10.0,
            'mae': 0.0,
            'mfe': 0.0,
        }
        backtest_mod._mark(position, {'time': 1, 'open': 100, 'high': 120.0, 'low': 95.0, 'close': 118.0}, 0.0)

        self.assertAlmostEqual(position['mfe'], 2.0)   # +20 on a 10 stop
        self.assertAlmostEqual(position['mae'], -0.5)  # −5 on a 10 stop

    def test_commission_is_charged_on_both_sides(self):
        position = {
            'direction': 'long',
            'entry': 100.0,
            'stop': 90.0,
            'target': 110.0,
            'size': 1.0,
            'risk_currency': 10.0,
            'distance': 10.0,
            'planned_rr': 1.0,
            'opened_at': 1_700_000_000_000,
            'reason': '',
            'mae': 0.0,
            'mfe': 1.0,
        }
        closed = {'price': 110.0, 'reason': 'target', 'time': 1_700_000_900_000}
        system = systems_mod.get('trend-pullback')

        free, _ = backtest_mod._book(dict(position), closed, 2000.0, 0.0, 'BTCUSD', '15m', system)
        charged, _ = backtest_mod._book(dict(position), closed, 2000.0, 50.0, 'BTCUSD', '15m', system)

        self.assertAlmostEqual(free['pnl_currency'], 10.0)
        self.assertLess(charged['pnl_currency'], free['pnl_currency'])

    def test_a_run_produces_rows_the_journal_can_read(self):
        """
        The whole reason the output is account-shaped: every existing analysis
        works on replayed trades with no special case.
        """
        rows = ramp(400, start=100.0, step=0.5)
        # Give it real structure to trade rather than a straight line.
        for i in range(0, 400, 7):
            rows[i]['low'] -= 3.0
            rows[i]['high'] += 3.0

        write_json(
            candles_mod.store_path('TESTUSD', '15'),
            {
                'version': 1,
                'symbol': 'TESTUSD',
                'interval': '15',
                'label': '15m',
                'source': 'test',
                'count': len(rows),
                'candles': rows,
            },
        )

        result = backtest_mod.run('donchian-breakout', 'TESTUSD', '15')
        path = backtest_mod.save(result)

        self.assertTrue(path.exists())

        # The payoff: the journal reader consumes it unchanged.
        trades = journal.load_trades(path)
        self.assertEqual(len(trades), result['trades'])
        if trades:
            self.assertTrue(all(t.setup_tag == 'donchian-breakout' for t in trades))
            # And so does the mistake detector.
            mistakes_mod.detect(trades)

    def test_combining_runs_lets_cohorts_be_compared(self):
        """
        A single-setup journal cannot produce a `losing_setup` rule — there is
        no rest of the book to measure against. Merging is what makes that
        family of rules reachable at all.
        """
        rows = ramp(400, start=100.0, step=0.5)
        for i in range(0, 400, 7):
            rows[i]['low'] -= 3.0
            rows[i]['high'] += 3.0

        write_json(
            candles_mod.store_path('TESTUSD', '15'),
            {
                'version': 1, 'symbol': 'TESTUSD', 'interval': '15', 'label': '15m',
                'source': 'test', 'count': len(rows), 'candles': rows,
            },
        )

        ids = []
        for name in ('donchian-breakout', 'trend-pullback'):
            result = backtest_mod.run(name, 'TESTUSD', '15')
            backtest_mod.save(result)
            ids.append(result['id'])

        merged = backtest_mod.combine(ids, name='merged')
        record = backtest_mod.load_run(merged)

        self.assertIsNotNone(record)
        combined = journal.load_trades(backtest_mod.runs_dir() / 'merged.json')
        singles = sum(len(journal.load_trades(backtest_mod.runs_dir() / f'{i}.json')) for i in ids)
        self.assertEqual(len(combined), singles)

        # Chronological, which is what the revenge-entry detector depends on.
        stamps = [t.closed_at for t in combined]
        self.assertEqual(stamps, sorted(stamps))

    def test_costs_are_charged_per_market_not_per_number(self):
        """
        A basis point is not the same trade in every market.

        Costs are a fraction of price and stops are a fraction of volatility. On
        5-minute EURUSD the smallest stop the engine permits is 0.8bp of price,
        so charging it the crypto schedule — 5bp a leg — opens every position
        fifteen R underwater and measures the fee, not the method. The guard is
        that a forex round trip must cost less than the tightest stop it is
        allowed to take.
        """
        for symbol, market in (('BTCUSD', 'crypto'), ('EURUSD', 'forex'),
                               ('GBPUSD', 'forex'), ('XAUUSD', 'metal')):
            self.assertEqual(backtest_mod.market_of(symbol), market, symbol)

        # Both legs pay commission; entry and a stopped exit pay slippage.
        round_trip = lambda c: 2 * c['commission_bps'] + 2 * c['slippage_bps']  # noqa: E731

        crypto = round_trip(backtest_mod.costs_for('BTCUSD'))
        forex = round_trip(backtest_mod.costs_for('EURUSD'))
        metal = round_trip(backtest_mod.costs_for('XAUUSD'))

        # 5-minute EURUSD moves about an eighth of what BTCUSD moves as a share
        # of price — 1.6bp of ATR against 12.5 — so its costs have to be smaller
        # by something like the same factor or the fee decides the study. The
        # bar is deliberately loose: what it catches is a return to one number
        # for every market, which is what made forex unmeasurable.
        self.assertLess(forex * 5, crypto)
        self.assertLess(metal, crypto)
        self.assertGreater(forex, 0, 'free trading is not a market either')

    def test_explicit_costs_beat_the_market_default(self):
        """
        The zero-cost comparison in README-brain depends on this: passing a
        number means "measure it at this cost", and only passing nothing means
        "charge what the instrument charges".
        """
        free = backtest_mod._costs('EURUSD', 0.0, 0.0, 0.01)
        self.assertEqual(free['commission_bps'], 0.0)
        self.assertEqual(free['slippage_bps'], 0.0)

        default = backtest_mod._costs('EURUSD', None, None, 0.01)
        self.assertEqual(default['commission_bps'], 0.35)
        self.assertEqual(default['market'], 'forex')

    def test_a_backtest_never_writes_to_the_live_rule_book(self):
        """
        The isolation that keeps a system's evidence separate from the model's.

        `learn()` is a subprocess and not worth spawning here; what matters is
        that its sandbox is a different directory from the live book, and that
        the live book is untouched by everything else in a run.
        """
        rows = ramp(400, start=100.0, step=0.5)
        write_json(
            candles_mod.store_path('TESTUSD', '15'),
            {
                'version': 1, 'symbol': 'TESTUSD', 'interval': '15', 'label': '15m',
                'source': 'test', 'count': len(rows), 'candles': rows,
            },
        )

        rules_mod.save_rulebook([])
        before = read_json(config.PATHS.rulebook)

        result = backtest_mod.run('donchian-breakout', 'TESTUSD', '15')
        backtest_mod.save(result)

        self.assertEqual(read_json(config.PATHS.rulebook), before)

        sandbox = backtest_mod.runs_dir() / f'{result["id"]}-brain'
        self.assertNotEqual(sandbox.resolve(), config.PATHS.brain_dir.resolve())


class TestCandleRouting(unittest.TestCase):
    """Routing only — nothing here touches the network."""

    def test_crypto_goes_to_binance_against_the_stablecoin(self):
        route = candles_mod.route('CRYPTO:BTCUSD')
        self.assertEqual(route['source'], 'binance')
        self.assertEqual(route['ticker'], 'BTCUSDT')

    def test_metals_are_proxied_to_futures_and_say_so(self):
        route = candles_mod.route('OANDA:XAUUSD')
        self.assertEqual(route['source'], 'yahoo')
        self.assertEqual(route['ticker'], 'GC=F')
        self.assertTrue(route['proxy'])

    def test_fx_pairs_get_the_yahoo_suffix(self):
        self.assertEqual(candles_mod.route('FX:EURUSD')['ticker'], 'EURUSD=X')

    def test_a_stock_is_passed_through(self):
        route = candles_mod.route('AAPL')
        self.assertEqual(route['source'], 'yahoo')
        self.assertEqual(route['ticker'], 'AAPL')

    def test_folding_builds_the_higher_timeframe(self):
        rows = [
            {'time': i, 'open': 10 + i, 'high': 20 + i, 'low': 5 + i, 'close': 15 + i, 'volume': 1}
            for i in range(8)
        ]
        folded = candles_mod.fold(rows, 4)

        self.assertEqual(len(folded), 2)
        self.assertEqual(folded[0]['open'], rows[0]['open'])
        self.assertEqual(folded[0]['close'], rows[3]['close'])
        self.assertEqual(folded[0]['high'], max(r['high'] for r in rows[:4]))
        self.assertEqual(folded[0]['low'], min(r['low'] for r in rows[:4]))


class TestDials(unittest.TestCase):
    """
    The needle, and mostly the refusal to move it.

    Most tests here register throwaway strategies into the registry and put it
    back afterwards, so that what is being measured is the arithmetic rather
    than whatever the shipped deck happens to say about a sine wave. The tests
    under "the shipped state" are the ones that look at the real registry.
    """

    def setUp(self):
        self._saved = dict(dials_mod.DIAL_STRATEGIES)
        dials_mod.DIAL_STRATEGIES.clear()

    def tearDown(self):
        dials_mod.DIAL_STRATEGIES.clear()
        dials_mod.DIAL_STRATEGIES.update(self._saved)

    @staticmethod
    def _candles(n=200):
        return [
            {'time': i * 60_000, 'open': 100, 'high': 101, 'low': 99, 'close': 100 + math.sin(i / 9), 'volume': 1}
            for i in range(n)
        ]

    @staticmethod
    def _always(name, category, direction, warmup=5, strength=None, group='Group'):
        return dials_mod.DialStrategy(
            name=name,
            group=group,
            description='',
            warmup=warmup,
            read=lambda ind, i, d=direction, s=strength: dials_mod.Vote(d, strength=s),
            category=category,
        )

    # -- the shipped state ------------------------------------------------

    def test_the_shipped_registry_is_well_formed(self):
        """
        The registry used to ship empty and this test guarded that. It now ships
        the vault's reads, so what it guards is their shape instead: every
        strategy needs a category (the page draws one dial per category), a
        group (the heading its leaf dial sits under), a warmup (or it votes off
        a half-warm indicator) and a callable read.

        A strategy that fails this does not draw a broken dial — it drags a real
        needle with an opinion nobody can trace.
        """
        self.assertTrue(self._saved, 'the shipped dial registry is empty')

        for name, strategy in self._saved.items():
            self.assertEqual(name, strategy.name, 'registry key must match the strategy name')
            self.assertIn(strategy.category, dials_mod.CATEGORIES, f'{name} has no valid category')
            self.assertTrue(strategy.group, f'{name} has no group')
            self.assertTrue(strategy.description, f'{name} has no description')
            self.assertGreater(strategy.warmup, 0, f'{name} has no warmup')
            self.assertTrue(callable(strategy.read), f'{name} has no read')

    def test_every_shipped_strategy_returns_a_vote_or_abstains(self):
        """
        A read may vote or return None. Anything else — a bare string, a float,
        a tuple — would be counted into an average as whatever it coerced to.
        """
        dials_mod.DIAL_STRATEGIES.update(self._saved)
        candles = self._candles(400)
        ind = Indicators(candles)

        for name, strategy in self._saved.items():
            for i in range(strategy.warmup, len(candles), 37):
                vote = strategy.read(ind, i)
                if vote is None:
                    continue
                if isinstance(vote, dials_mod.Abstain):
                    self.assertTrue(vote.reason, f'{name} abstained without saying why')
                    continue
                self.assertIsInstance(vote, dials_mod.Vote, f'{name} returned {type(vote).__name__}')
                self.assertIn(vote.direction, ('buy', 'sell', 'neutral'), f'{name} voted {vote.direction!r}')
                self.assertGreaterEqual(vote.value, -1.0, f'{name} deflected past a full sell')
                self.assertLessEqual(vote.value, 1.0, f'{name} deflected past a full buy')

    def test_no_shipped_strategy_can_see_the_future(self):
        """
        The same guarantee `patterns` and `systems` are held to, at the level
        that actually moves a needle.

        A read of bar `i` must not change when the bars after it are removed.
        Anything that fails this is reading a chart the user could not have
        been looking at, and it will fail this way silently — the dial will
        simply look better than it is.
        """
        dials_mod.DIAL_STRATEGIES.update(self._saved)
        candles = trending_candles(360)
        full = Indicators(candles)

        def shape(vote):
            if isinstance(vote, dials_mod.Vote):
                return (vote.direction, round(vote.value, 9))
            return None

        for at in (300, 340):
            truncated = Indicators(candles[: at + 1])
            for name, strategy in self._saved.items():
                if at < strategy.warmup:
                    continue
                self.assertEqual(
                    shape(strategy.read(full, at)),
                    shape(strategy.read(truncated, at)),
                    f'{name} read bar {at} differently with the later bars present',
                )

    def test_the_shipped_deck_covers_every_category_but_news(self):
        """
        News is computed in newsbias.js from the calendar, not from candles, so
        this module registers nothing for it. Every other category has to have
        something in it, or the page draws a dial that can never read.
        """
        registered = {s.category for s in self._saved.values()}

        self.assertEqual(registered, set(dials_mod.CATEGORIES) - {'News'})

    def test_a_strategy_in_an_unknown_category_is_refused(self):
        with self.assertRaises(ValueError):
            dials_mod.register(self._always('stray', 'Vibes', 'buy'))

    # -- the empty cases --------------------------------------------------

    def test_an_empty_registry_draws_no_gauges(self):
        payload = dials_mod.read(self._candles())

        self.assertTrue(payload['ok'])
        self.assertTrue(payload['empty'])
        self.assertEqual(payload['gauges'], [])
        self.assertEqual(payload['strategies'], 0)

    def test_an_empty_registry_never_reports_neutral(self):
        """
        Neutral is a market opinion. Having read nothing is not one, and the
        block handed to the model has to keep them apart.
        """
        text = dials_mod.describe(dials_mod.read(self._candles()))

        self.assertIn('no reading', text.lower())
        self.assertNotIn('Neutral', text)

    def test_every_strategy_abstaining_is_also_no_reading(self):
        dials_mod.register(
            dials_mod.DialStrategy('quiet', 'Group', '', 5, lambda ind, i: None, 'Indicators')
        )
        payload = dials_mod.read(self._candles())

        self.assertTrue(payload['empty'])
        self.assertEqual(payload['gauges'], [])
        self.assertEqual(len(payload['abstained']), 1)

    # -- every dial is listed, voting or not ------------------------------

    def test_a_placeholder_bar_at_the_end_is_not_what_gets_read(self):
        """
        A feed pads a closed market with candles that never traded — same
        price four ways, no volume. Reading one is reading nothing: it has no
        range to divide by, it is neither an up candle nor a down one, and a
        third of the deck goes silent at once on a bar that does not exist.
        """
        candles = self._candles(200)
        for candle in candles[-6:]:
            flat = candle['close']
            candle.update(open=flat, high=flat, low=flat, close=flat, volume=0)

        dials_mod.register(self._always('a', 'Indicators', 'buy'))
        payload = dials_mod.read(candles)

        self.assertEqual(payload['at'], 193)
        self.assertEqual(payload['skipped'], 6)
        self.assertEqual(payload['bar_time'], candles[193]['time'])

    def test_a_named_bar_is_read_even_if_it_never_traded(self):
        """`at` is a caller stepping through history and it means what it says."""
        candles = self._candles(200)
        flat = candles[-1]['close']
        candles[-1].update(open=flat, high=flat, low=flat, close=flat)

        dials_mod.register(self._always('a', 'Indicators', 'buy'))

        self.assertEqual(dials_mod.read(candles, at=199)['at'], 199)

    def test_an_abstention_can_say_why(self):
        """
        A deck full of "no opinion on this bar" is indistinguishable from a
        deck that is broken. The reason is what tells the two apart.
        """
        dials_mod.register(
            dials_mod.DialStrategy(
                'quiet', 'Group', 'd', 5,
                lambda ind, i: dials_mod.Abstain('this feed carries no volume'),
                'Indicators',
            )
        )

        payload = dials_mod.read(self._candles())

        self.assertEqual(payload['dials'][0]['reason'], 'this feed carries no volume')
        self.assertEqual(payload['abstained'][0]['reason'], 'this feed carries no volume')

    def test_an_abstention_is_never_counted_as_a_vote(self):
        dials_mod.register(self._always('a', 'Indicators', 'buy'))
        dials_mod.register(
            dials_mod.DialStrategy(
                'b', 'Group', 'd', 5, lambda ind, i: dials_mod.Abstain('nope'), 'Indicators'
            )
        )

        category = dials_mod.read(self._candles())['gauges'][1]

        self.assertEqual(category['score'], 1.0)
        self.assertEqual(category['counts'], {'buy': 1, 'neutral': 0, 'sell': 0})

    def test_most_of_the_deck_reads_a_real_chart(self):
        """
        The regression that matters, and the one this file did not have.

        Every dial was individually correct while the deck as a whole was
        useless: the event reads only looked at the bar in front of them, so on
        a real series two thirds of them abstained at once and the categories
        they fed showed "no reading". A dial that says nothing 99% of the time
        is broken — this asserts the deck as a whole, which is the level the
        failure actually lived at.
        """
        dials_mod.DIAL_STRATEGIES.update(self._saved)
        payload = dials_mod.read(trending_candles(400))

        reading = [d for d in payload['dials'] if d['direction'] is not None]
        self.assertGreater(
            len(reading),
            len(payload['dials']) * 0.6,
            f'only {len(reading)} of {len(payload["dials"])} dials had an opinion',
        )

        for category in ('Strategies', 'Indicators', 'Math', 'Other'):
            live = [d for d in reading if d['category'] == category]
            self.assertTrue(live, f'the whole {category} category went silent')

    def test_no_shipped_strategy_abstains_without_a_reason(self):
        """
        `None` is still allowed and still means the same thing. What is not
        allowed is a shipped dial using it, because the page draws that as
        "no opinion on this bar" and the reader cannot tell whether the dial
        looked and shrugged or fell over.
        """
        dials_mod.DIAL_STRATEGIES.update(self._saved)
        candles = trending_candles(400)
        ind = Indicators(candles)

        bare = set()
        for name, strategy in self._saved.items():
            for i in range(strategy.warmup, len(candles), 23):
                if strategy.read(ind, i) is None:
                    bare.add(name)
                    break

        self.assertEqual(bare, set(), 'these dials abstain without saying why')

    def test_an_abstaining_strategy_still_appears_in_the_list(self):
        """
        The page lets a reader switch a dial off, which means it has to draw
        the dial. A strategy that vanished from the payload on the bars it had
        no opinion about would take its switch with it, and the deck would
        rearrange itself under the reader's hands between readings.
        """
        dials_mod.register(self._always('loud', 'Indicators', 'buy'))
        dials_mod.register(
            dials_mod.DialStrategy('quiet', 'Group', '', 5, lambda ind, i: None, 'Indicators')
        )

        payload = dials_mod.read(self._candles())
        listed = {d['name']: d for d in payload['dials']}

        self.assertEqual(set(listed), {'loud', 'quiet'})
        self.assertIsNone(listed['quiet']['direction'])
        self.assertEqual(listed['quiet']['reason'], 'no opinion on this bar')
        self.assertEqual(listed['loud']['direction'], 'buy')

    def test_a_cold_strategy_is_listed_with_what_it_is_waiting_for(self):
        dials_mod.register(self._always('slow', 'Indicators', 'buy', warmup=500))

        payload = dials_mod.read(self._candles(200))

        self.assertTrue(payload['empty'])
        self.assertIn('needs 500 bars', payload['dials'][0]['reason'])
        self.assertIn('needs 500 bars', payload['abstained'][0]['reason'])

    # -- scoring ----------------------------------------------------------

    def test_a_unanimous_category_pins_the_needle(self):
        dials_mod.register(self._always('a', 'Indicators', 'buy'))
        dials_mod.register(self._always('b', 'Indicators', 'buy'))

        payload = dials_mod.read(self._candles())
        summary, category = payload['gauges']

        self.assertEqual(category['name'], 'Indicators')
        self.assertEqual(category['score'], 1.0)
        self.assertEqual(category['label'], 'Strong buy')
        self.assertEqual(summary['score'], 1.0)

    def test_disagreement_lands_between_them(self):
        dials_mod.register(self._always('up', 'Indicators', 'buy'))
        dials_mod.register(self._always('down', 'Math', 'sell'))

        payload = dials_mod.read(self._candles())

        self.assertEqual(payload['gauges'][0]['name'], dials_mod.SUMMARY)
        self.assertEqual(payload['gauges'][0]['score'], 0.0)
        self.assertEqual(payload['gauges'][0]['label'], 'Neutral')

    def test_summary_averages_categories_not_votes(self):
        """
        Nine indicators against one structural read is 1-1 on the Summary, not
        9-1. A category is a kind of evidence, and a kind of evidence does not
        get louder by being implemented more times.
        """
        for n in range(9):
            dials_mod.register(self._always(f'osc{n}', 'Indicators', 'sell'))
        dials_mod.register(self._always('structure', 'Strategies', 'buy'))

        payload = dials_mod.read(self._candles())
        summary = payload['gauges'][0]

        self.assertEqual(summary['score'], 0.0)
        # Per-vote averaging would have given -0.8 and a "Strong sell" face.
        self.assertEqual(summary['label'], 'Neutral')

    def test_the_categories_keep_their_declared_order(self):
        """
        The page draws the gauges in the order they arrive. Registration order
        is not that order — a reader should not find the deck rearranged
        because a Math dial happened to be the first to have an opinion today.
        """
        dials_mod.register(self._always('m', 'Math', 'buy'))
        dials_mod.register(self._always('o', 'Other', 'buy'))
        dials_mod.register(self._always('s', 'Strategies', 'buy'))

        names = [g['name'] for g in dials_mod.read(self._candles())['gauges']]

        self.assertEqual(names, [dials_mod.SUMMARY, 'Strategies', 'Math', 'Other'])

    def test_abstentions_are_excluded_rather_than_counted_neutral(self):
        """
        Two buys and a strategy with no view is Strong buy. Counting the
        abstention as Neutral would drag it to +0.67 and a plain Buy.
        """
        dials_mod.register(self._always('a', 'Indicators', 'buy'))
        dials_mod.register(self._always('b', 'Indicators', 'buy'))
        dials_mod.register(
            dials_mod.DialStrategy('c', 'Group', '', 5, lambda ind, i: None, 'Indicators')
        )

        category = dials_mod.read(self._candles())['gauges'][1]

        self.assertEqual(category['score'], 1.0)
        self.assertEqual(category['counts'], {'buy': 2, 'neutral': 0, 'sell': 0})

    def test_an_explicit_neutral_vote_does_count(self):
        """The other half of the rule above: a stated Neutral is a reading."""
        dials_mod.register(self._always('a', 'Indicators', 'buy'))
        dials_mod.register(self._always('b', 'Indicators', 'neutral'))

        category = dials_mod.read(self._candles())['gauges'][1]

        self.assertEqual(category['score'], 0.5)
        self.assertEqual(category['counts'], {'buy': 1, 'neutral': 1, 'sell': 0})

    # -- strength ---------------------------------------------------------

    def test_a_weak_vote_deflects_less_than_a_certain_one(self):
        """
        RSI at 71 and RSI at 96 are both sells and they are not the same
        claim. A dial that could not say so would have to pick one of the two
        lies: either every marginal read is a Strong sell, or no read ever is.
        """
        dials_mod.register(self._always('firm', 'Indicators', 'sell'))
        dials_mod.register(self._always('faint', 'Math', 'sell', strength=0.2))

        gauges = {g['name']: g for g in dials_mod.read(self._candles())['gauges']}

        self.assertEqual(gauges['Indicators']['score'], -1.0)
        self.assertEqual(gauges['Math']['score'], -0.2)
        self.assertEqual(gauges['Indicators']['label'], 'Strong sell')
        self.assertEqual(gauges['Math']['label'], 'Sell')

    def test_the_direction_owns_the_sign_not_the_strength(self):
        """
        A read that hands back a positive strength on a sell has a bug in it.
        Resolving that in favour of the stated direction keeps the bug where a
        reader can see it — in the note — instead of quietly inverting a vote.
        """
        self.assertEqual(dials_mod.Vote('sell', strength=0.6).value, -0.6)
        self.assertEqual(dials_mod.Vote('sell', strength=-0.6).value, -0.6)
        self.assertEqual(dials_mod.Vote('buy', strength=-0.6).value, 0.6)

    def test_strength_cannot_shout_down_a_whole_category(self):
        self.assertEqual(dials_mod.Vote('buy', strength=7).value, 1.0)
        self.assertEqual(dials_mod.Vote('sell', strength=7).value, -1.0)

    def test_a_neutral_vote_has_no_strength_to_give(self):
        self.assertEqual(dials_mod.Vote('neutral', strength=0.9).value, 0.0)

    def test_a_vote_with_no_strength_is_a_full_deflection(self):
        """A read that is genuinely binary should not be penalised for saying so."""
        self.assertEqual(dials_mod.Vote('buy').value, 1.0)
        self.assertEqual(dials_mod.Vote('sell').value, -1.0)

    # -- bands ------------------------------------------------------------

    def test_the_bands_are_tradingviews(self):
        for score, expected in [
            (-1.0, 'Strong sell'),
            (-0.51, 'Strong sell'),
            (-0.5, 'Sell'),
            (-0.11, 'Sell'),
            (-0.1, 'Neutral'),
            (0.0, 'Neutral'),
            (0.09, 'Neutral'),
            (0.1, 'Buy'),
            (0.49, 'Buy'),
            (0.5, 'Strong buy'),
            (1.0, 'Strong buy'),
        ]:
            self.assertEqual(dials_mod.label_for(score), expected, f'score {score}')

    # -- not falling over -------------------------------------------------

    def test_one_broken_strategy_does_not_take_the_dial_down(self):
        def explode(ind, i):
            raise ValueError('bad indicator')

        dials_mod.register(dials_mod.DialStrategy('boom', 'Group', '', 5, explode, 'Indicators'))
        dials_mod.register(self._always('fine', 'Indicators', 'buy'))

        payload = dials_mod.read(self._candles())

        self.assertTrue(payload['ok'])
        self.assertEqual(payload['gauges'][1]['score'], 1.0)
        self.assertIn('bad indicator', payload['abstained'][0]['reason'])

    def test_no_candles_is_an_error_not_a_needle(self):
        payload = dials_mod.read([])

        self.assertFalse(payload['ok'])
        self.assertEqual(payload['gauges'], [])

    def test_a_bar_outside_the_series_is_refused(self):
        self.assertFalse(dials_mod.read(self._candles(10), at=99)['ok'])

    def test_registering_the_same_name_twice_is_refused(self):
        dials_mod.register(self._always('a', 'Indicators', 'buy'))
        with self.assertRaises(KeyError):
            dials_mod.register(self._always('a', 'Math', 'sell'))

    # -- what the model is handed -----------------------------------------

    def test_the_block_names_every_dial_and_its_votes(self):
        dials_mod.register(self._always('ema-stack', 'Indicators', 'buy'))

        text = dials_mod.describe(dials_mod.read(self._candles()))

        self.assertIn('Summary: Strong buy', text)
        self.assertIn('Indicators: Strong buy', text)
        self.assertIn('ema-stack: buy', text)

    def test_reading_the_last_bar_by_default(self):
        dials_mod.register(self._always('a', 'Indicators', 'buy'))
        candles = self._candles(200)

        payload = dials_mod.read(candles)

        self.assertEqual(payload['at'], 199)
        self.assertEqual(payload['price'], candles[-1]['close'])
        self.assertEqual(payload['bar_time'], candles[-1]['time'])


def bars(spec: list[tuple[float, float, float, float]], volume: float = 100.0) -> list[dict]:
    """Candles from (open, high, low, close) tuples, so a shape can be written out by hand."""
    return [
        {'time': i * 60_000, 'open': o, 'high': h, 'low': l, 'close': c, 'volume': volume}
        for i, (o, h, l, c) in enumerate(spec)
    ]


class TestPatterns(unittest.TestCase):
    """
    The vault's shapes, and the two properties that make them worth having:
    they mean what the source says, and they cannot see the future.
    """

    # -- fair value gaps ---------------------------------------------------

    def test_a_bullish_gap_is_bounded_by_the_wicks(self):
        """
        Candle 1's HIGH to candle 3's LOW. Gaps use wicks; order blocks use
        bodies. Getting that backwards moves the entry by the length of a wick,
        every time, silently.
        """
        ind = Indicators(bars([(10, 11, 9, 10), (11, 16, 11, 15), (16, 18, 14, 17)]))

        gap = patterns.fair_value_gap(ind, 2)

        self.assertIsNotNone(gap)
        self.assertEqual(gap.kind, 'bisi')
        self.assertEqual((gap.low, gap.high), (11, 14))
        self.assertEqual(gap.midpoint, 12.5)

    def test_overlapping_candles_are_not_a_gap(self):
        ind = Indicators(bars([(10, 15, 9, 14), (14, 16, 13, 15), (15, 17, 12, 16)]))
        self.assertIsNone(patterns.fair_value_gap(ind, 2))

    def test_a_gap_traded_through_is_no_longer_open(self):
        """
        Consumed means price traded through the FAR edge. A gap price merely
        poked into is still open — which is the whole basis of the breakaway
        trade, where the source wants it left partially open.
        """
        shape = [(10, 11, 9, 10), (11, 16, 11, 15), (16, 18, 14, 17)]
        poked = Indicators(bars(shape + [(17, 17, 12, 16)]))
        through = Indicators(bars(shape + [(17, 17, 10, 11)]))

        self.assertEqual(len(patterns.open_gaps(poked, 3)), 1)
        self.assertEqual(patterns.open_gaps(through, 3), [])

    # -- order blocks ------------------------------------------------------

    def test_an_order_block_is_the_whole_consecutive_run(self):
        """
        Not the last down-close candle — every consecutive one, anchored on the
        highest open. Lecture 7 is explicit and it is the difference between the
        level the algorithm references and a level several handles below it.
        """
        ind = Indicators(
            bars([
                (30, 30, 28, 28),   # down-close
                (28, 28, 26, 26),   # down-close
                (26, 27, 25, 25),   # down-close — the run
                (25, 40, 25, 39),   # the impulse away
            ])
        )

        block = patterns.order_block(ind, 3, 'bullish')

        self.assertIsNotNone(block)
        self.assertEqual((block.start, block.end), (0, 2))
        self.assertEqual(block.anchor, 30.0)

    def test_a_block_with_no_impulse_away_is_not_a_block(self):
        """An order block is never an island unto itself."""
        ind = Indicators(bars([(30, 30, 28, 28), (28, 28, 26, 26), (26, 27, 25, 25)]))
        self.assertIsNone(patterns.order_block(ind, 2, 'bullish'))

    # -- sweeps ------------------------------------------------------------

    def test_a_sweep_needs_price_to_close_back_inside(self):
        """
        Through the level and back is a sweep; through the level and onward is a
        break. Every reversal strategy in the vault says the same thing about
        the second one — the idea is dead, do not fade it.
        """
        # Long enough for ATR(14) to be warm, with one unambiguous swing high
        # at bar 15 and three confirming bars either side of it.
        base = [(10, 11, 9, 10)] * 12
        base += [(10, 12, 9, 11), (11, 14, 10, 13), (13, 16, 12, 15)]
        base += [(15, 20, 14, 16)]                      # the swing high, at 20
        base += [(16, 17, 14, 15), (15, 16, 13, 14), (14, 15, 12, 13)]

        rejected = Indicators(bars(base + [(13, 22, 13, 14)]))   # through 20, closed back under
        broke = Indicators(bars(base + [(13, 22, 13, 21.5)]))    # through 20, closed above

        last = len(base)
        swept = patterns.sweep(rejected, last)
        self.assertIsNotNone(swept)
        self.assertEqual(swept.side, 'buy')
        self.assertEqual(swept.level, 20)
        self.assertIsNone(patterns.sweep(broke, last))

    # -- displacement ------------------------------------------------------

    def test_a_wide_indecisive_candle_is_not_displacement(self):
        """
        Both halves of "large decisive candles" are tested. A bar with a huge
        range that closed mid-range is a fight, not displacement, and
        displacement is the gate on every trade in the AwakeFX method.
        """
        preamble = [(100, 101, 99, 100)] * 30

        decisive = Indicators(bars(preamble + [(100, 112, 100, 111)]))
        indecisive = Indicators(bars(preamble + [(100, 112, 88, 101)]))

        self.assertIsNotNone(patterns.displacement(decisive, 30))
        self.assertIsNone(patterns.displacement(indecisive, 30))

    # -- volume imbalance --------------------------------------------------

    def test_a_volume_imbalance_reads_bodies_and_ignores_wicks(self):
        """
        Lecture 16's definition, and two parts of it are counter-intuitive: the
        candles' directions are irrelevant, and an overlapping wick does not
        negate it.
        """
        overlapping_wicks = Indicators(bars([(10, 12, 9, 11), (13, 15, 10, 14)]))
        touching_bodies = Indicators(bars([(10, 12, 9, 11), (11, 15, 10, 14)]))

        self.assertEqual(patterns.volume_imbalance(overlapping_wicks, 1), (11, 13))
        self.assertIsNone(patterns.volume_imbalance(touching_bodies, 1))

    # -- immediate rebalance ----------------------------------------------

    def test_the_rebalance_must_happen_on_the_very_next_candle(self):
        """
        The one-candle validity window is what makes this mechanical. A
        rebalance three bars later is a different event and does not carry the
        meaning.
        """
        preamble = [(100, 101, 99, 100)] * 25
        big = (100, 100, 90, 90)

        immediate = Indicators(bars(preamble + [big, (90, 100, 90, 95)]))
        late = Indicators(bars(preamble + [big, (90, 92, 89, 91), (91, 100, 90, 95)]))

        self.assertEqual(patterns.immediate_rebalance(immediate, 26), 'bearish')
        self.assertIsNone(patterns.immediate_rebalance(late, 27))

    # -- regime and condition ---------------------------------------------

    def test_ar1_recovers_a_known_coefficient(self):
        rng = random.Random(11)
        closes, previous = [100.0], 0.0
        for _ in range(400):
            shock = rng.gauss(0, 0.01)
            current = -0.6 * previous + shock          # strongly mean reverting
            closes.append(closes[-1] * math.exp(current))
            previous = current

        ind = Indicators(bars([(c, c, c, c) for c in closes]))
        w, r2 = patterns.ar1(ind, len(closes) - 1, window=400)

        self.assertLess(w, -0.3, 'a mean-reverting series should fit a negative coefficient')
        self.assertGreater(r2, 0.1)
        self.assertEqual(patterns.ar1_label(ind, len(closes) - 1, window=400), 'mean_reverting')

    def test_white_noise_is_labelled_neutral(self):
        """
        The deadband and the R-squared floor, doing their job. A signed
        coefficient explaining nothing is noise wearing a regime name, and it is
        exactly what a model will narrate as a confident call.
        """
        rng = random.Random(3)
        closes = [100.0]
        for _ in range(400):
            closes.append(closes[-1] * math.exp(rng.gauss(0, 0.01)))

        ind = Indicators(bars([(c, c, c, c) for c in closes]))
        self.assertEqual(patterns.ar1_label(ind, len(closes) - 1, window=400), 'neutral')

    def test_no_clear_condition_is_the_common_answer_on_noise(self):
        """
        Forcing a three-way classification when the honest answer is "unclear"
        is how bad trades get manufactured. On random data the classifier should
        mostly refuse.
        """
        rng = random.Random(7)
        candles = []
        price = 100.0
        for i in range(400):
            price *= math.exp(rng.gauss(0, 0.004))
            candles.append({'time': i * 60_000, 'open': price, 'high': price * 1.002,
                            'low': price * 0.998, 'close': price, 'volume': 10})

        ind = Indicators(candles)
        unclear = sum(1 for i in range(200, 400) if patterns.condition(ind, i) == 'no_clear_condition')

        self.assertGreater(unclear, 100, 'the classifier is finding structure in noise')

    # -- the property that makes all of it usable --------------------------

    def test_no_detector_can_see_the_future(self):
        """
        The no-look-ahead guarantee, for the pattern layer.

        Every detector is run over a full history and over a truncated copy, and
        the answers at the shared indices must be identical. A detector that
        reached forward would make every strategy above it look better than it
        is, and would look completely normal doing so.
        """
        rng = random.Random(5)
        candles = []
        price = 100.0
        for i in range(320):
            open_ = price
            price *= math.exp(rng.gauss(0, 0.01))
            high = max(open_, price) * 1.003
            low = min(open_, price) * 0.997
            candles.append({'time': i * 60_000, 'open': open_, 'high': high,
                            'low': low, 'close': price, 'volume': rng.randint(50, 150)})

        full = Indicators(candles)
        truncated = Indicators(candles[:260])

        checks = {
            'fair_value_gap': lambda ind, i: patterns.fair_value_gap(ind, i),
            'displacement': lambda ind, i: patterns.displacement(ind, i),
            'sweep': lambda ind, i: patterns.sweep(ind, i),
            'structure_shift': lambda ind, i: patterns.structure_shift(ind, i),
            'volume_imbalance': lambda ind, i: patterns.volume_imbalance(ind, i),
            'immediate_rebalance': lambda ind, i: patterns.immediate_rebalance(ind, i),
            'relative_equal_highs': lambda ind, i: patterns.relative_equal_highs(ind, i),
            'order_block_bull': lambda ind, i: patterns.order_block(ind, i, 'bullish'),
            'condition': lambda ind, i: patterns.condition(ind, i),
            'ar1_label': lambda ind, i: patterns.ar1_label(ind, i),
        }

        for name, read in checks.items():
            for i in range(210, 260):
                self.assertEqual(read(full, i), read(truncated, i), f'{name} reached forward at bar {i}')


class TestVaultSystems(unittest.TestCase):
    """The executable strategies, and the rules they are not allowed to break."""

    @staticmethod
    def _noisy(n=900, seed=13):
        rng = random.Random(seed)
        candles = []
        price = 100.0
        for i in range(n):
            open_ = price
            price *= math.exp(rng.gauss(0, 0.012))
            high = max(open_, price) * (1 + abs(rng.gauss(0, 0.004)))
            low = min(open_, price) * (1 - abs(rng.gauss(0, 0.004)))
            candles.append({'time': i * 900_000, 'open': open_, 'high': high,
                            'low': low, 'close': price, 'volume': rng.randint(50, 150)})
        return candles

    def test_every_system_has_a_document_to_be_scored_against(self):
        """
        `setup_tag` is the only link between an executable system and the
        markdown document it is the code form of, so it has to resolve to
        exactly one.

        Matching no document makes a backtest an orphan — replayable, never
        attributed. Matching *two* is worse and much harder to notice: the
        matcher is substring-based in both directions, so a document tagged
        `pullback` silently swallows every other pullback strategy's results and
        both documents report a verdict computed from the other's trades.
        """
        documents = strategies_mod.load_strategies(
            Path(__file__).resolve().parent.parent / 'brain-data' / 'strategies'
        )
        if not documents:
            self.skipTest('no strategy documents on this checkout')

        for name, system in systems_mod.SYSTEMS.items():
            trade = make_trade(name, setup=system.setup_tag)
            matched = [d.name for d in documents if strategies_mod.matches(d, trade)]
            self.assertEqual(
                len(matched), 1,
                f'system "{name}" tagged {system.setup_tag!r} matches {matched or "no documents"}',
            )

    def test_no_system_returns_a_stop_the_engine_would_refuse(self):
        """
        The live account refuses any stop closer than MIN_STOP_ATR — note 22 §4,
        "inside normal noise". Replay has to refuse what the account refuses, or
        the backtest is measuring a system that cannot trade.
        """
        candles = self._noisy()
        ind = Indicators(candles)

        for name, system in systems_mod.SYSTEMS.items():
            for i in range(system.warmup, len(candles)):
                signal = system.signal(ind, i)
                if signal is None:
                    continue
                atr = ind.atr(14)[i]
                distance = abs(ind.closes[i] - signal.stop)
                self.assertGreaterEqual(
                    distance, systems_mod.MIN_STOP_ATR * atr - 1e-9,
                    f'{name} returned a {distance / atr:.2f} ATR stop at bar {i}',
                )

    def test_no_system_returns_a_stop_on_the_wrong_side(self):
        """
        A long whose stop sits above the close is not a tight stop, it is a
        sign error — and the engine would open it and close it immediately.
        """
        candles = self._noisy(seed=29)
        ind = Indicators(candles)

        for name, system in systems_mod.SYSTEMS.items():
            for i in range(system.warmup, len(candles)):
                signal = system.signal(ind, i)
                if signal is None:
                    continue
                close = ind.closes[i]
                if signal.direction == 'long':
                    self.assertLess(signal.stop, close, f'{name} long stop above the close at {i}')
                    self.assertGreater(signal.target, close, f'{name} long target below the close at {i}')
                else:
                    self.assertGreater(signal.stop, close, f'{name} short stop below the close at {i}')
                    self.assertLess(signal.target, close, f'{name} short target above the close at {i}')

    def test_no_system_can_see_the_future(self):
        """
        Same guarantee as the pattern layer, at the level that actually places
        trades. Truncating the history must not change a signal that was already
        decided.
        """
        candles = self._noisy(seed=41)
        full = Indicators(candles)
        truncated = Indicators(candles[:700])

        for name, system in systems_mod.SYSTEMS.items():
            for i in range(max(system.warmup, 650), 700):
                a, b = system.signal(full, i), system.signal(truncated, i)
                self.assertEqual(a, b, f'{name} reached forward at bar {i}')


if __name__ == '__main__':
    unittest.main(verbosity=2)
