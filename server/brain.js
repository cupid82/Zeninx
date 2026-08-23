/**
 * The Node side of the wire to the Python brain.
 *
 * `brain/` has had an HTTP surface since it was written — `/brief` returns the
 * exact block that belongs in the prompt — and nothing ever called it. So the
 * loop was open: Qwen traded, the journal recorded it, the brain drew
 * conclusions, and those conclusions sat in `brain-data/` where the model could
 * never see them. This module closes it.
 *
 *   analyst.js  ──GET /brief──>  brain  ──> rules + lessons into the prompt
 *   a trade closes ──POST /reflect──>  brain  ──> rule book updated
 *
 * Three properties matter here, and all three are about failure rather than
 * success, because the brain is an enhancement and the app has to work without
 * it exactly as it did before:
 *
 * FIRST: nothing throws. Every export resolves to a null-ish value on any
 * failure — no Python, wrong Python, port taken, service crashed mid-run. The
 * same reasoning main.js applies to Ollama: charts, the paper account and the
 * journal do not need it, so its absence is a missing feature, not an error.
 *
 * SECOND: the brief is never allowed to stall a run. Autotrade is a loop with a
 * model generating at ~7 tok/s behind it; a brain that takes two seconds to
 * answer has spent more than it is worth. The fetch is on a short timeout and a
 * timeout is treated as "no brief", not as a problem to report.
 *
 * THIRD: one brain per process. `start()` is idempotent and concurrent callers
 * share the one promise, so a burst of Autotrade runs at boot cannot spawn four
 * interpreters racing for the same port.
 */

const { spawn, spawnSync } = require('child_process');
const path = require('path');
const { ROOT } = require('./paths');

const PORT = Number(process.env.ZENIN_BRAIN_PORT) || 8077;
const HOST = '127.0.0.1';
const BASE = `http://${HOST}:${PORT}`;

/**
 * How long to wait on a brief before giving up and trading without it.
 *
 * Deliberately short. The brief is read from files the brain already has in
 * memory, so a healthy service answers in single-digit milliseconds; anything
 * approaching a second means it is wedged, and waiting longer only makes the
 * trading loop worse.
 */
const BRIEF_TIMEOUT_MS = 1500;

/** A learning cycle runs permutation tests. Slower, and nothing waits on it. */
const REFLECT_TIMEOUT_MS = 60_000;

/** How long to wait for a freshly spawned interpreter to answer /health. */
const BOOT_TIMEOUT_MS = 20_000;

/**
 * Interpreters to try, in order.
 *
 * `py -3` first on Windows: it is the launcher that ships with python.org
 * installs and resolves the real interpreter, whereas a bare `python` on a
 * stock Windows box is often the Store stub that prints an advert and exits 9009.
 */
const CANDIDATES =
  process.platform === 'win32'
    ? [['py', ['-3']], ['python', []], ['python3', []]]
    : [['python3', []], ['python', []]];

let child = null;
let starting = null;
let resolved = null; // { command, prefix } once an interpreter is known to work

/** Set once, so a missing Python is reported to the console exactly one time. */
let reportedMissing = false;

/* ---------------- finding an interpreter ---------------- */

/**
 * The first candidate that can actually import the package.
 *
 * `-c "import brain"` rather than `--version`: an interpreter that exists but
 * cannot see `brain/` — a different install, a cwd surprise — is useless here,
 * and finding that out now gives a clear message instead of a spawn that dies
 * half a second later with a traceback nobody reads.
 */
function findPython() {
  if (resolved !== null) return resolved;

  for (const [command, prefix] of CANDIDATES) {
    try {
      const probe = spawnSync(command, [...prefix, '-c', 'import brain'], {
        cwd: ROOT,
        timeout: 10_000,
        windowsHide: true,
      });
      if (probe.status === 0) {
        resolved = { command, prefix };
        return resolved;
      }
    } catch {
      // Not installed, or not on PATH. Try the next one.
    }
  }

  resolved = false;
  return false;
}

/* ---------------- talking to it ---------------- */

async function request(route, { method = 'GET', timeout = BRIEF_TIMEOUT_MS, body } = {}) {
  // BaseHTTPRequestHandler reads a fixed Content-Length and nothing else, so a
  // bodyless POST must still declare zero — without it the handler blocks on a
  // read that never arrives.
  const payload = body === undefined ? undefined : JSON.stringify(body);

  const res = await fetch(`${BASE}${route}`, {
    method,
    signal: AbortSignal.timeout(timeout),
    body: payload,
    headers:
      method === 'POST'
        ? payload === undefined
          ? { 'Content-Length': '0' }
          : { 'Content-Type': 'application/json' }
        : undefined,
  });
  if (!res.ok) throw new Error(`brain ${route} returned ${res.status}`);
  return res.json();
}

/** Is something already answering on the port? */
async function health(timeout = 800) {
  try {
    return await request('/health', { timeout });
  } catch {
    return null;
  }
}

/* ---------------- lifecycle ---------------- */

/**
 * Ensure the brain is running, and return whether it is.
 *
 * An already-running service is adopted rather than replaced — the same
 * courtesy main.js extends to a user's own `ollama serve`. Someone debugging
 * with `python -m brain serve` in a terminal keeps their process and their logs.
 */
async function start() {
  if (starting) return starting;

  starting = (async () => {
    const existing = await health();
    if (existing) return { ok: true, adopted: true, root: existing.root };

    const python = findPython();
    if (!python) {
      if (!reportedMissing) {
        reportedMissing = true;
        console.log(
          '  Brain           NOT STARTED — no Python found that can import brain/\n' +
          '                  install Python 3.10+ and the learning loop turns itself on',
        );
      }
      return { ok: false, error: 'no usable python' };
    }

    child = spawn(
      python.command,
      [...python.prefix, '-m', 'brain', 'serve', '--port', String(PORT)],
      {
        cwd: ROOT,
        // The brain reads paper-account.json and qwen-memory.json from its own
        // root. Passing it explicitly means a packaged app whose files live in
        // %APPDATA% works the same as a dev run.
        env: { ...process.env, ZENIN_ROOT: process.env.ZENIN_ROOT || ROOT, PYTHONUNBUFFERED: '1' },
        windowsHide: true,
      },
    );

    // Its stdout is the banner and its stderr is tracebacks. Both are worth
    // seeing, prefixed so they are not mistaken for the Node server's own.
    child.stdout.on('data', (buf) => process.stdout.write(prefixed(buf)));
    child.stderr.on('data', (buf) => process.stderr.write(prefixed(buf)));

    child.on('exit', (code) => {
      child = null;
      // A clean exit is a stop we asked for. A crash is worth one line.
      if (code) console.log(`  Brain           exited with code ${code}`);
    });

    const deadline = Date.now() + BOOT_TIMEOUT_MS;
    while (Date.now() < deadline) {
      if (!child) return { ok: false, error: 'brain exited during startup' };
      const up = await health(500);
      if (up) return { ok: true, adopted: false, root: up.root };
      await new Promise((r) => setTimeout(r, 200));
    }

    return { ok: false, error: 'brain did not answer in time' };
  })();

  const outcome = await starting;

  // Only a success is remembered. A failed start should be retryable — the user
  // may be installing Python while the app is open.
  if (!outcome.ok) starting = null;

  return outcome;
}

function prefixed(buf) {
  return String(buf)
    .split('\n')
    .filter((line) => line.trim())
    .map((line) => `  [brain] ${line}\n`)
    .join('');
}

/**
 * Stop a brain we started. One we adopted is left alone.
 *
 * The pipes are torn down before the kill and the handle is unref'd after it.
 * Killing a child on Windows and calling `process.exit` in the same tick trips
 * a libuv assertion — the stdio handles are still mid-close when the loop is
 * torn out from under them — and the process dies with a C-level abort message
 * instead of exiting. Dropping the streams first removes the handles that
 * assertion is about.
 */
function stop() {
  if (child) {
    child.stdout?.removeAllListeners();
    child.stderr?.removeAllListeners();
    child.stdout?.destroy();
    child.stderr?.destroy();
    child.kill();
    child.unref();
    child = null;
  }
  starting = null;
}

/* ---------------- what the app actually asks for ---------------- */

/**
 * The block of learned rules and lessons for this symbol, or '' if there is
 * nothing to say or nobody to ask.
 *
 * Returning '' rather than null is deliberate: the caller drops it straight
 * into an array that is filtered on `!== ''`, so an absent brain and an empty
 * brain take the same path and there is no branch to get wrong.
 */
async function brief(symbol, interval) {
  try {
    const query = new URLSearchParams({ symbol: symbol || '', interval: interval || '' });
    const payload = await request(`/brief?${query}`);
    return typeof payload?.text === 'string' ? payload.text : '';
  } catch {
    return '';
  }
}

/**
 * Run a learning cycle. Fire-and-forget: nothing waits on the result.
 *
 * Called when a trade closes, which is the only moment new evidence exists.
 * A 409 means a cycle is already running — the service refuses concurrent
 * cycles so they cannot race on the rule book — and that is a normal outcome,
 * not a failure worth logging.
 */
async function reflect() {
  try {
    return await request('/reflect', { method: 'POST', timeout: REFLECT_TIMEOUT_MS });
  } catch {
    return null;
  }
}

/** Straight passthrough for the Resources mode: /rules, /record, /mistakes, … */
async function get(route, timeout = 10_000) {
  try {
    return await request(route, { timeout });
  } catch (err) {
    return { error: err.message };
  }
}

/**
 * Passthrough for the writing routes: /data, /backtest, /compare, /dials.
 *
 * The job-starting routes answer immediately, so the timeout covers the reply
 * and not the work — a five-year download keeps paging long after this has
 * returned, and /jobs is how its progress is followed. /dials is the exception:
 * it does its work inline, but its work is arithmetic over a few thousand bars
 * and finishes in milliseconds.
 */
async function post(route, { body, timeout = 15_000 } = {}) {
  try {
    return await request(route, { method: 'POST', timeout, body });
  } catch (err) {
    return { error: err.message };
  }
}

module.exports = { start, stop, health, brief, reflect, get, post, PORT, BASE };
