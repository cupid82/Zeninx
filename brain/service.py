"""
A small HTTP surface, so the Node app can ask the brain what it knows.

    GET  /health                          is it up
    GET  /brief?symbol=XAUUSD&interval=15 the block to put in the prompt
    GET  /rules                           the rule book
    GET  /record                          the account, in R
    GET  /mistakes                        what keeps going wrong
    GET  /strategies                      documents and their results
    POST /reflect                         run a learning cycle now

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

from . import config, journal, mistakes as mistakes_mod, reflect
from . import rules as rules_mod, strategies as strategies_mod
from .brief import build as build_brief
from .stats import describe_edge, summarise


#: Only one learning cycle at a time. Two concurrent cycles would race on the
#: rulebook file, and the second would overwrite the first's conclusions.
_cycle_lock = threading.Lock()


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

            self._send(404, {'error': f'no route {url.path}'})

        except Exception as err:  # noqa: BLE001 — never take the service down
            self._send(500, {'error': str(err)})

    def do_POST(self):  # noqa: N802
        url = urlparse(self.path)

        if url.path != '/reflect':
            self._send(404, {'error': f'no route {url.path}'})
            return

        # Drain the body even when unused, or the client sees a reset.
        length = int(self.headers.get('Content-Length') or 0)
        if length:
            self.rfile.read(length)

        if not _cycle_lock.acquire(blocking=False):
            self._send(409, {'error': 'a learning cycle is already running'})
            return

        try:
            self._send(200, reflect.run_cycle())
        except Exception as err:  # noqa: BLE001
            self._send(500, {'error': str(err)})
        finally:
            _cycle_lock.release()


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
