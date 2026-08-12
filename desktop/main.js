/**
 * Zenin desktop — a native window around the existing localhost app.
 *
 * The rule this file follows: the app itself is not modified, not refactored,
 * and not reimplemented. `server.js` runs exactly as `npm start` runs it, and
 * the window is a browser pointed at it. Everything below is boot order and
 * lifecycle — nothing here knows what a candle is.
 *
 *   1. Make sure Ollama is up; start it if it is not.
 *   2. Put a writable copy of the app in userData and run it from there.
 *   3. Fork server.js on a free port with PORT set.
 *   4. Wait for it to answer, then point the window at it.
 *
 * Step 2 needs a word. The app writes its state next to its own source
 * (`paper-account.json`, `qwen-memory.json`, `qwen-drawings.json` are all
 * `path.join(__dirname, …)`), and an installed program directory is the wrong
 * place to keep a trading journal — it may be read-only, and an uninstall would
 * take the record with it. Copying the payload to %APPDATA% is what makes the
 * app work unmodified: it keeps `__dirname` writable and keeps the journal
 * across upgrades. It is the wrapper bending, not the app.
 */

const { app, BrowserWindow, Menu, dialog, shell } = require('electron');
const { fork, spawn } = require('child_process');
const fs = require('fs');
const http = require('http');
const net = require('net');
const path = require('path');

/** Where the packaged copy of the project lives. */
const PAYLOAD = app.isPackaged
  ? path.join(process.resourcesPath, 'app-src')
  : path.join(__dirname, 'app-src');

/** Where it actually runs from — writable, and outlives an uninstall. */
const WORK_DIR = path.join(app.getPath('userData'), 'app');
const STAMP = path.join(WORK_DIR, '.payload-version');
const LOG_FILE = path.join(app.getPath('userData'), 'zenin.log');

/**
 * The app's own runtime state. Seeded from the payload on a first install,
 * never overwritten afterwards — an upgrade replaces code, not the journal.
 */
const STATE_PATHS = new Set([
  'paper-account.json',
  'qwen-memory.json',
  'qwen-drawings.json',
  'brain-data',
]);

const OLLAMA = process.env.OLLAMA_HOST || 'http://127.0.0.1:11434';

/**
 * Port search starts above the 3000 the web version uses, so running both at
 * once is normal rather than a collision.
 */
const PORT_FROM = 3100;
const PORT_TRIES = 40;

let win = null;
let server = null;
let ollamaProc = null;
let appUrl = '';
let quitting = false;
let restarts = 0;

/* ------------------------------------------------------------------ utils */

function log(line) {
  const stamped = `[${new Date().toISOString()}] ${line}`;
  console.log(stamped);
  try {
    fs.appendFileSync(LOG_FILE, `${stamped}\n`);
  } catch {
    /* logging must never be the thing that breaks startup */
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** True if something answers HTTP at `url` within `timeout` ms. */
function probe(url, timeout = 1500) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout }, (res) => {
      res.resume();
      resolve(res.statusCode > 0 && res.statusCode < 500);
    });
    req.on('timeout', () => req.destroy());
    req.on('error', () => resolve(false));
  });
}

/** Poll `check` until it passes or `timeout` ms elapse. */
async function waitFor(check, { timeout = 30000, interval = 400 } = {}) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (await check()) return true;
    await sleep(interval);
  }
  return false;
}

/** First port in the range nothing is listening on. */
async function freePort() {
  for (let port = PORT_FROM; port < PORT_FROM + PORT_TRIES; port += 1) {
    const open = await new Promise((resolve) => {
      const probeServer = net
        .createServer()
        .once('error', () => resolve(false))
        .once('listening', () => probeServer.close(() => resolve(true)))
        .listen(port, '127.0.0.1');
    });
    if (open) return port;
  }
  throw new Error(`no free port between ${PORT_FROM} and ${PORT_FROM + PORT_TRIES}`);
}

/** Update the line of text on the boot screen. */
async function status(text) {
  log(text);
  if (!win || win.isDestroyed()) return;
  try {
    await win.webContents.executeJavaScript(
      `window.setStatus && window.setStatus(${JSON.stringify(text)})`,
    );
  } catch {
    /* window may have navigated already */
  }
}

/* ------------------------------------------------------------------ ollama */

function ollamaCandidates() {
  const { LOCALAPPDATA, ProgramFiles } = process.env;
  return [
    process.env.OLLAMA_EXE,
    LOCALAPPDATA && path.join(LOCALAPPDATA, 'Programs', 'Ollama', 'ollama.exe'),
    ProgramFiles && path.join(ProgramFiles, 'Ollama', 'ollama.exe'),
    process.env['ProgramFiles(x86)'] &&
      path.join(process.env['ProgramFiles(x86)'], 'Ollama', 'ollama.exe'),
  ].filter((p) => p && fs.existsSync(p));
}

/**
 * Ollama is the one service the app cannot do without — the model lives there.
 * If it is already running we leave it alone (it is usually the tray app, and
 * it is not ours to stop); if it is not, we start `ollama serve` ourselves and
 * stop it again on quit.
 */
async function ensureOllama() {
  if (await probe(`${OLLAMA}/api/tags`)) return { ok: true, started: false };

  const exe = ollamaCandidates()[0] || 'ollama.exe';
  await status('Starting Ollama…');

  try {
    ollamaProc = spawn(exe, ['serve'], {
      detached: false,
      stdio: 'ignore',
      windowsHide: true,
    });
    ollamaProc.on('error', (err) => log(`ollama spawn failed: ${err.message}`));
  } catch (err) {
    log(`ollama spawn threw: ${err.message}`);
    return { ok: false, started: false };
  }

  const up = await waitFor(() => probe(`${OLLAMA}/api/tags`), { timeout: 40000 });
  return { ok: up, started: up };
}

/* ----------------------------------------------------------------- payload */

/**
 * Mirror PAYLOAD into WORK_DIR, leaving any existing runtime state in place.
 * Runs on first start and after every version change.
 */
function installPayload() {
  const version = `${app.getVersion()}${app.isPackaged ? '' : '-dev'}`;
  const current = fs.existsSync(STAMP) ? fs.readFileSync(STAMP, 'utf8').trim() : null;
  const seeding = !fs.existsSync(WORK_DIR);

  // In development the payload changes constantly, so always re-copy.
  if (!seeding && current === version && app.isPackaged) return { copied: 0, seeding };

  let copied = 0;

  const walk = (src, dest, rel) => {
    fs.mkdirSync(dest, { recursive: true });

    for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
      const key = rel ? `${rel}/${entry.name}` : entry.name;
      const from = path.join(src, entry.name);
      const to = path.join(dest, entry.name);

      // The journal and the model's memory belong to the user, not the build.
      if (STATE_PATHS.has(key) && fs.existsSync(to)) continue;

      if (entry.isDirectory()) {
        walk(from, to, key);
      } else if (entry.isFile()) {
        fs.copyFileSync(from, to);
        copied += 1;
      }
    }
  };

  walk(PAYLOAD, WORK_DIR, '');
  fs.writeFileSync(STAMP, version);
  return { copied, seeding };
}

/* ------------------------------------------------------------------ server */

/** Fork server.js under Electron's bundled Node. No system Node required. */
function startServer(port) {
  const child = fork(path.join(WORK_DIR, 'server.js'), [], {
    cwd: WORK_DIR,
    env: { ...process.env, PORT: String(port), ELECTRON_RUN_AS_NODE: '1' },
    execPath: process.execPath,
    stdio: ['ignore', 'pipe', 'pipe', 'ipc'],
    windowsHide: true,
  });

  const relay = (stream, tag) =>
    stream.on('data', (chunk) => {
      const text = String(chunk).trimEnd();
      if (text) log(`${tag} ${text}`);
    });

  relay(child.stdout, 'server');
  relay(child.stderr, 'server!');

  child.on('exit', (code, signal) => {
    if (quitting) return;
    log(`server exited (code ${code}, signal ${signal})`);
    onServerLost();
  });

  return child;
}

/** The server died with the app still open — bring it back, a few times. */
async function onServerLost() {
  server = null;

  if (restarts >= 3) {
    dialog.showErrorBox(
      'Zenin',
      'The local server stopped and could not be restarted.\n\n' +
        `Details are in:\n${LOG_FILE}`,
    );
    return;
  }

  restarts += 1;
  log(`restarting server (attempt ${restarts})`);

  try {
    const port = await freePort();
    server = startServer(port);
    if (await waitFor(() => probe(`http://127.0.0.1:${port}/`), { timeout: 20000 })) {
      appUrl = `http://127.0.0.1:${port}/`;
      if (win && !win.isDestroyed()) win.loadURL(appUrl);
    }
  } catch (err) {
    log(`restart failed: ${err.message}`);
  }
}

/* ------------------------------------------------------------------ window */

function createWindow() {
  win = new BrowserWindow({
    width: 1500,
    height: 940,
    minWidth: 900,
    minHeight: 600,
    backgroundColor: '#0d1117',
    title: 'Zenin',
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  });

  win.once('ready-to-show', () => win.show());

  // Links to anywhere but our own server open in the real browser; a popup to
  // our own pages gets a real window.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (appUrl && url.startsWith(appUrl.replace(/\/$/, ''))) return { action: 'allow' };
    shell.openExternal(url);
    return { action: 'deny' };
  });

  win.on('closed', () => {
    win = null;
  });

  return win;
}

function buildMenu() {
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      {
        label: 'File',
        submenu: [
          {
            label: 'Open in Browser',
            click: () => appUrl && shell.openExternal(appUrl),
          },
          { type: 'separator' },
          { role: 'quit' },
        ],
      },
      {
        label: 'View',
        submenu: [
          { role: 'reload' },
          { role: 'forceReload' },
          { role: 'toggleDevTools' },
          { type: 'separator' },
          { role: 'resetZoom' },
          { role: 'zoomIn' },
          { role: 'zoomOut' },
          { type: 'separator' },
          { role: 'togglefullscreen' },
        ],
      },
      {
        label: 'Data',
        submenu: [
          {
            label: 'Open Data Folder',
            click: () => shell.openPath(WORK_DIR),
          },
          {
            label: 'Open Log File',
            click: () => shell.openPath(LOG_FILE),
          },
        ],
      },
      {
        label: 'Help',
        submenu: [
          {
            label: 'About Zenin',
            click: () =>
              dialog.showMessageBox(win, {
                type: 'info',
                title: 'Zenin',
                message: `Zenin ${app.getVersion()}`,
                detail: [
                  `Serving   ${appUrl || 'not started'}`,
                  `Ollama    ${OLLAMA}`,
                  `Data      ${WORK_DIR}`,
                  `Electron  ${process.versions.electron}`,
                  `Node      ${process.versions.node}`,
                ].join('\n'),
                buttons: ['Close'],
              }),
          },
        ],
      },
    ]),
  );
}

/* -------------------------------------------------------------------- boot */

async function boot() {
  buildMenu();
  createWindow();
  await win.loadFile(path.join(__dirname, 'boot.html'));

  await status('Preparing application files…');
  const { copied, seeding } = installPayload();
  log(`payload ready in ${WORK_DIR} (${copied} files copied${seeding ? ', first run' : ''})`);

  const ollama = await ensureOllama();
  if (!ollama.ok) {
    // Not fatal: the charts, the paper account and the journal all work
    // without a model. Only chat and Auto mode need one.
    await status('Ollama is not responding — charts will load, chat will not.');
    await sleep(1200);
  } else {
    await status(ollama.started ? 'Ollama started.' : 'Ollama already running.');
  }

  await status('Starting local server…');
  const port = await freePort();
  server = startServer(port);

  const ready = await waitFor(() => probe(`http://127.0.0.1:${port}/`), { timeout: 30000 });
  if (!ready) throw new Error(`server did not answer on port ${port} within 30s`);

  appUrl = `http://127.0.0.1:${port}/`;
  await status('Ready.');
  log(`serving ${appUrl}`);

  await win.loadURL(appUrl);
}

/* --------------------------------------------------------------- lifecycle */

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.setAppUserModelId('com.zenin.desktop');

  app.on('second-instance', () => {
    if (!win || win.isDestroyed()) return;
    if (win.isMinimized()) win.restore();
    win.focus();
  });

  app.whenReady().then(() =>
    boot().catch((err) => {
      log(`boot failed: ${err.stack || err.message}`);
      dialog.showErrorBox('Zenin could not start', `${err.message}\n\nLog:\n${LOG_FILE}`);
      app.quit();
    }),
  );

  app.on('window-all-closed', () => app.quit());

  app.on('before-quit', () => {
    quitting = true;

    if (server) {
      server.kill();
      server = null;
    }

    // Only stop Ollama if this app is the one that started it.
    if (ollamaProc && !ollamaProc.killed) {
      try {
        spawn('taskkill', ['/pid', String(ollamaProc.pid), '/T', '/F'], {
          stdio: 'ignore',
          windowsHide: true,
        });
      } catch {
        ollamaProc.kill();
      }
    }
  });
}
