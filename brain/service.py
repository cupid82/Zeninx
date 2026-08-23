"""
A small HTTP surface, so the Node app can ask the brain what it knows.

    GET  /health                          is it up
    GET  /brief?symbol=XAUUSD&interval=15 the block to put in the prompt
    GET  /rules                           the rule book
    GET  /record                          the account, in R
    GET  /mistakes                        what keeps going wrong
    GET  /strategies                      documents and their results
    POST /reflect                         run a learning cycle now

What the Dials mode drives:

    GET  /dials/strategies                what the dials are made of
    POST /dials                           read them on candles sent in the body

Learning from history — what the Resources mode drives:

    GET  /library                         cached candle series
    GET  /systems                         strategies that can be replayed
    POST /checkup                         replay every strategy over every series
    POST /stop                            ask running jobs to stop
    GET  /runs                            past backtests
    GET  /run?id=…                        one run, with the rules it produced
    GET  /parity                          do the Python indicators still match market.js
    GET  /jobs                            long-running work, with progress
    POST /data?symbol=…&interval=…&years= download candles
    POST /backtest?system=…&symbol=…      replay one system, then learn from it
    POST /compare?symbol=…&interval=…     replay every system and rank them

Downloading five years of 15m candles is a minute of paging and a backtest over
70,000 bars is a few seconds. Both would sit on an HTTP request long enough for
a browser to give up, so the POSTs above start a job and return immediately;
`/jobs` is how the page follows along. The work runs on a thread, one job at a
time per kind, and the result stays readable until the service restarts.

Bound to 127.0.0.1 and nothing else. This serves the contents of a trading
journal and the reasoning built on top of it; there is no authentication here
because there is no route in from off the machine, and adding a token would be
security theatre over a loopback socket.

`/reflect` is the only endpoint that writes, and it writes only to the brain's
own files — `paper-account.json` is never opened for writing anywhere in this
package.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import backtest as backtest_mod, candles as candles_mod, config, journal
from . import dials as dials_mod, mistakes as mistakes_mod, reflect
from . import rules as rules_mod, strategies as strategies_mod, systems as systems_mod
from .brief import build as build_brief
from .models import utcnow
from .stats import describe_edge, summarise


#: Only one learning cycle at a time. Two concurrent cycles would race on the
#: rulebook file, and the second would overwrite the first's conclusions.
_cycle_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

#: job id -> record. Deliberately in memory and deliberately not persisted: a
#: job is a thing happening now, and a restart means it is not happening any
#: more. What it *produced* is on disk and is found through /runs and /library.
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_job_seq = 0


def _start_job(kind: str, label: str, work) -> dict:
    """
    Run `work(update, stopping)` on a thread and return the job record.

    Refuses a second job of the same kind while one is running. Two downloads of
    the same series would race on one cache file, and two backtests at once on a
    4B-model machine just make each other slow.

    `stopping()` answers True once someone has asked for the job to end. It is
    cooperative on purpose — a thread killed mid-write leaves a half-written
    JSON file behind, and a half-written backtest is worse than one that was
    never run. Long jobs check it between units of work, so Stop means "finish
    the strategy you are on and keep what is already saved", never "abandon the
    file you are holding open".
    """
    global _job_seq

    with _jobs_lock:
        busy = next(
            (j for j in _jobs.values() if j['kind'] == kind and j['status'] == 'running'),
            None,
        )
        if busy:
            return {**busy, 'rejected': f'already running: {busy["label"]}'}

        _job_seq += 1
        job = {
            'id': f'{kind}-{_job_seq}',
            'kind': kind,
            'label': label,
            'status': 'running',
            'progress': '',
            'started_at': utcnow(),
            'finished_at': None,
            'result': None,
            'error': None,
            'stop_requested': False,
        }
        _jobs[job['id']] = job

    def update(text: str) -> None:
        job['progress'] = text

    def stopping() -> bool:
        return bool(job['stop_requested'])

    def runner() -> None:
        try:
            job['result'] = work(update, stopping)
            job['status'] = 'stopped' if job['stop_requested'] else 'done'
        except Exception as err:  # noqa: BLE001 — a failed job is data, not a crash
            job['error'] = str(err)
            job['status'] = 'failed'
        finally:
            job['finished_at'] = utcnow()

    threading.Thread(target=runner, daemon=True).start()
    return job


def _stop_jobs(kind: str = '') -> list[dict]:
    """
    Ask every running job — or every one of `kind` — to stop at its next check.

    Returns what was asked, so the caller can say "nothing was running" rather
    than pretending it stopped something.
    """
    asked = []
    with _jobs_lock:
        for job in _jobs.values():
            if job['status'] != 'running':
                continue
            if kind and job['kind'] != kind:
                continue
            job['stop_requested'] = True
            job['progress'] = f'{job["progress"]} — stopping'.lstrip(' —')
            asked.append({'id': job['id'], 'label': job['label']})
    return asked


class Handler(BaseHTTPRequestHandler):
    server_version = 'QwenBrain/1.0'

    # ---- plumbing --------------------------------------------------------

    def _send(self, code: int, payload) -> None:
        body = json.dumps(payload, indent=2, ensure_ascii=False, default=str).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        """Quiet by default — one line per poll would drown the console."""
        if config.PATHS.root and __debug__ and getattr(self.server, 'verbose', False):
            super().log_message(fmt, *args)

    # ---- routes ----------------------------------------------------------

    def do_GET(self):  # noqa: N802 — BaseHTTPRequestHandler's naming
        url = urlparse(self.path)
        query = parse_qs(url.query)
        one = lambda key, default='': (query.get(key) or [default])[0]  # noqa: E731

        try:
            if url.path == '/health':
                self._send(200, {'ok': True, 'root': str(config.PATHS.root)})
                return

            if url.path == '/brief':
                self._send(200, build_brief(one('symbol'), one('interval')))
                return

            if url.path == '/rules':
                book = rules_mod.load_rulebook()
                include_retired = one('all') in ('1', 'true', 'yes')
                shown = book if include_retired else [r for r in book if r.state != 'retired']
                self._send(
                    200,
                    {
                        'summary': rules_mod.summarise_book(book),
                        'rules': [r.to_dict() for r in shown],
                    },
                )
                return

            if url.path == '/record':
                trades = journal.load_trades()
                summary = summarise([t.r_multiple for t in trades])
                self._send(
                    200,
                    {
                        'account': journal.account_snapshot(),
                        'record': summary.to_dict(),
                        'verdict': describe_edge(summary),
                    },
                )
                return

            if url.path == '/mistakes':
                trades = journal.load_trades()
                found = mistakes_mod.detect(trades)
                self._send(
                    200,
                    {
                        'trades_examined': len(trades),
                        'tally': mistakes_mod.tally(found),
                        'mistakes': [m.to_dict() for m in found],
                    },
                )
                return

            if url.path == '/strategies':
                trades = journal.load_trades()
                docs = strategies_mod.build_index(trades)
                self._send(
                    200,
                    {
                        'strategies': [s.to_dict() for s in docs],
                        'unmatched': strategies_mod.unmatched_setups(docs, trades),
                    },
                )
                return

            # ---- history ------------------------------------------------

            if url.path == '/library':
                self._send(200, {'series': candles_mod.library()})
                return

            if url.path == '/systems':
                self._send(200, {'systems': systems_mod.listing()})
                return

            # What the dials are made of. The page asks once, on load, so it
            # can say "no strategies loaded" without having to fetch candles
            # first just to be told there was nothing to read them with.
            if url.path == '/dials/strategies':
                self._send(
                    200,
                    {'strategies': dials_mod.listing(), 'count': len(dials_mod.DIAL_STRATEGIES)},
                )
                return

            # Past replays, newest first — but only of strategies that still
            # exist. Renaming or deleting a system leaves its old runs on disk,
            # and a list that keeps showing them is claiming the app has
            # strategies it does not have. The files are harmless; listing them
            # is not.
            if url.path == '/runs':
                known = set(systems_mod.SYSTEMS)

                def current(run):
                    parts = run.get('combined_from')
                    if parts:
                        # A merge is only current if everything in it still is.
                        return all(part.get('system') in known for part in parts)
                    return run.get('system') in known

                runs = [run for run in backtest_mod.library() if current(run)]
                self._send(200, {'runs': runs, 'total': len(runs)})
                return

            # Every system on one ladder: how many work, how many do not, and
            # which written strategies were never in the running at all.
            if url.path == '/scoreboard':
                from . import scoreboard as scoreboard_mod

                self._send(200, scoreboard_mod.build())
                return

            # Which backend candles are on, and how full it is.
            if url.path == '/store':
                from . import store as store_mod

                self._send(200, store_mod.status())
                return

            if url.path == '/run':
                run_id = one('id')
                record = backtest_mod.load_run(run_id)
                if not record:
                    self._send(404, {'error': f'no backtest called {run_id}'})
                    return

                rules_found = backtest_mod.learned_rules(run_id)
                self._send(
                    200,
                    {
                        **(record.get('meta') or {}),
                        'rules': rules_found,
                        'active_rules': [r for r in rules_found if r.get('state') == 'active'],
                        # The journal itself can be 5,000 rows. The tail is
                        # enough to see what the trades look like; the file is
                        # there for anyone who wants all of it.
                        'recent_trades': (record.get('journal') or [])[-40:],
                    },
                )
                return

            if url.path == '/parity':
                from .parity import check

                self._send(200, check())
                return

            if url.path == '/jobs':
                with _jobs_lock:
                    # By start time, not by id — ids are strings, so sorting on
                    # them puts job 10 before job 2.
                    self._send(
                        200,
                        {'jobs': sorted(_jobs.values(), key=lambda j: (j['started_at'], j['id']))},
                    )
                return

            self._send(404, {'error': f'no route {url.path}'})

        except Exception as err:  # noqa: BLE001 — never take the service down
            self._send(500, {'error': str(err)})

    def do_POST(self):  # noqa: N802
        url = urlparse(self.path)
        query = parse_qs(url.query)
        one = lambda key, default='': (query.get(key) or [default])[0]  # noqa: E731

        # Always drained, even when unused, or the client sees a reset.
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''

        try:
            # POST /dials — read the registered strategies on candles sent in
            # the body.
            #
            # The candles come from the caller rather than from this package's
            # own cache, and that is the whole point: `candles.py` holds years
            # of downloaded history for backtesting, while the dials describe
            # the bar on the screen right now. Node already has that series
            # live in market.js, and one source for "what the chart shows"
            # means the dials cannot disagree with the chart.
            if url.path == '/dials':
                body = json.loads(raw or b'{}')
                candles = body.get('candles') or []
                if not isinstance(candles, list):
                    self._send(400, {'error': 'candles must be an array'})
                    return

                payload = dials_mod.read(candles, body.get('at'))
                self._send(
                    200,
                    {
                        **payload,
                        'symbol': body.get('symbol'),
                        'interval': body.get('interval'),
                        'text': dials_mod.describe(payload),
                    },
                )
                return

            if url.path == '/reflect':
                if not _cycle_lock.acquire(blocking=False):
                    self._send(409, {'error': 'a learning cycle is already running'})
                    return
                try:
                    self._send(200, reflect.run_cycle())
                finally:
                    _cycle_lock.release()
                return

            if url.path == '/data':
                symbol = one('symbol')
                interval = one('interval', '15')
                years = float(one('years', '2') or 2)
                if not symbol:
                    self._send(400, {'error': 'pass ?symbol='})
                    return

                def download(update, stopping):
                    record = candles_mod.download(
                        symbol,
                        interval,
                        years=years,
                        progress=lambda n: update(f'{n:,} bars'),
                    )
                    return {
                        'symbol': record['symbol'],
                        'interval': record['interval'],
                        'count': record['count'],
                        'source': record['source'],
                        **candles_mod.coverage(record),
                    }

                self._send(
                    200,
                    _start_job('data', f'{candles_mod.normalise(symbol)} {interval}', download),
                )
                return

            if url.path == '/backtest':
                system = one('system')
                symbol = one('symbol')
                interval = one('interval', '15')
                if not system or not symbol:
                    self._send(400, {'error': 'pass ?system= and ?symbol='})
                    return

                def replay(update, stopping):
                    update('replaying')
                    result = backtest_mod.run(system, symbol, interval)
                    backtest_mod.save(result)
                    update(f'{result["trades"]} trades — learning')
                    report = backtest_mod.learn(result['id'])
                    return {
                        **{k: v for k, v in result.items() if k != 'journal'},
                        'learned': report['rules'],
                        'mistakes': report['mistakes'],
                    }

                self._send(
                    200,
                    _start_job('backtest', f'{system} on {candles_mod.normalise(symbol)} {interval}', replay),
                )
                return

            if url.path == '/compare':
                symbol = one('symbol')
                interval = one('interval', '15')
                if not symbol:
                    self._send(400, {'error': 'pass ?symbol='})
                    return

                def compare(update, stopping):
                    run_ids = []
                    ranked = []
                    for name in systems_mod.SYSTEMS:
                        if stopping():
                            break
                        update(f'replaying {name}')
                        result = backtest_mod.run(name, symbol, interval)
                        backtest_mod.save(result)
                        run_ids.append(result['id'])
                        ranked.append(
                            {
                                'system': name,
                                'trades': result['trades'],
                                'expectancy': result['record'].get('expectancy'),
                                'win_rate': result['record'].get('win_rate'),
                                'verdict': result['verdict'],
                                'id': result['id'],
                            }
                        )

                    update('merging and learning')
                    merged = backtest_mod.combine(
                        run_ids, name=f'compare-{candles_mod.normalise(symbol)}-{interval}'.lower()
                    )
                    report = backtest_mod.learn(merged)
                    found = backtest_mod.learned_rules(merged)

                    return {
                        'id': merged,
                        'ranked': ranked,
                        'trades': report['trades'],
                        'verdict': report['verdict'],
                        'rules': [r for r in found if r.get('state') == 'active'],
                        # The rules only a comparison can produce: one setup
                        # measured against the others on the same candles.
                        'cohort_rules': [
                            r
                            for r in found
                            if r.get('state') == 'active' and str(r.get('code', '')).startswith('losing_')
                        ],
                    }

                self._send(
                    200,
                    _start_job('backtest', f'comparing every system on {candles_mod.normalise(symbol)} {interval}', compare),
                )
                return

            # Replay every strategy over every series that has been downloaded.
            #
            # This is the Start button. `/backtest` answers "how did this one do
            # on this symbol" and `/compare` answers it for one symbol; neither
            # answers the question the scoreboard is for, which is "of
            # everything I have written, what survives, and on which market".
            # Cheaper than it looks: the work is one pass per system per series
            # and each result is saved as it lands, so stopping half way leaves
            # a smaller scoreboard rather than none.
            if url.path == '/checkup':
                symbol = one('symbol')
                interval = one('interval')

                library = candles_mod.library()
                # The label travels with the pair so progress reads "BTCUSD 15m"
                # rather than "BTCUSD 15" — the same words the picker used.
                series = [
                    (row['symbol'], row['interval'], row.get('label') or row['interval'])
                    for row in library
                    if not symbol or (row['symbol'] == candles_mod.normalise(symbol)
                                      and (not interval or str(row['interval']) == interval))
                ]
                if not series:
                    self._send(400, {'error': 'no candles downloaded yet — do step 1 first'})
                    return

                names = list(systems_mod.SYSTEMS)

                def checkup(update, stopping):
                    ran, skipped, failed = [], [], []
                    run_ids = []
                    done = 0

                    # One pass per series, every strategy asked about each bar
                    # before moving on — see `backtest.run_many`. Replaying them
                    # one at a time recomputes the same gap, sweep and profile
                    # readings twenty-eight times over the same candles, which is
                    # where a nine-minute check of one series went.
                    for index, (sym, iv, label) in enumerate(series, start=1):
                        where = f'{sym} {label}'
                        head = f'{index}/{len(series)} · {where}'
                        update(f'{head} · starting')

                        def tick(bar, bars, head=head, where=where):
                            update(f'{head} · bar {bar:,} of {bars:,}')

                        try:
                            outcome = backtest_mod.run_many(
                                names, sym, iv, progress=tick, stopping=stopping
                            )
                        except FileNotFoundError as err:
                            failed.append({'symbol': sym, 'timeframe': label, 'error': str(err)})
                            continue
                        except Exception as err:  # noqa: BLE001
                            failed.append({'symbol': sym, 'timeframe': label, 'error': str(err)})
                            continue

                        # Stopped mid-pass. Nothing is saved for this series —
                        # a partial replay is a wrong sample, not a short one —
                        # and every series before it is already on disk.
                        if outcome is None:
                            return {
                                'stopped': True,
                                'ran': ran, 'skipped': skipped, 'failed': failed,
                                'completed': done, 'series': len(series),
                            }

                        results, short = outcome
                        for row in short:
                            skipped.append({**row, 'symbol': sym, 'timeframe': label})

                        update(f'{head} · saving {len(results)} results')
                        for result in results:
                            backtest_mod.save(result)
                            done += 1
                            run_ids.append(result['id'])
                            ran.append({
                                'system': result['system'],
                                'symbol': result['symbol'],
                                'timeframe': result['timeframe'],
                                'trades': result['trades'],
                                'wins': result['record'].get('wins'),
                                'losses': result['record'].get('losses'),
                                'win_rate': result['record'].get('win_rate'),
                                'expectancy': result['record'].get('expectancy'),
                                'verdict': result['verdict'],
                                'id': result['id'],
                            })

                    return {
                        'stopped': False,
                        'ran': ran, 'skipped': skipped, 'failed': failed,
                        'completed': done, 'series': len(series),
                        'runs': run_ids,
                    }

                job_label = (
                    f'checking {len(names)} strategies on {len(series)} series'
                    if len(series) > 1
                    else f'checking {len(names)} strategies on {series[0][0]} {series[0][2]}'
                )
                self._send(200, _start_job('backtest', job_label, checkup))
                return

            # The Stop button. Cooperative — see `_start_job`.
            if url.path == '/stop':
                asked = _stop_jobs(one('kind'))
                self._send(200, {'stopping': asked, 'count': len(asked)})
                return

            self._send(404, {'error': f'no route {url.path}'})

        except Exception as err:  # noqa: BLE001
            self._send(500, {'error': str(err)})


def serve(port: int = 8077, host: str = '127.0.0.1') -> None:
    """Run until interrupted."""
    config.PATHS.ensure()

    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.verbose = False

    print(f'\n  Qwen brain     http://{host}:{port}')
    print(f'  Reading        {config.PATHS.account.name}, {config.PATHS.memory.name}')
    print(f'  Writing        {config.PATHS.brain_dir}')
    print('\n  GET /brief?symbol=XAUUSD&interval=15   POST /reflect\n')

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\n  stopped\n')
    finally:
        httpd.server_close()
