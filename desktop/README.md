# Zenin — desktop

A native Windows window around the app in the repository root. The app itself is
unchanged: `server.js` runs exactly as `npm start` runs it, and the window is a
browser pointed at it. The web version keeps working, at the same time, on the
same machine.

> **Where this is built.** The build workspace on the original machine is
> `D:\zenin_desktop` — that is where `node_modules`, the Electron cache and the
> installer live, kept out of the project directory on purpose. This folder is
> the versioned copy of that workspace's source: the same `main.js`,
> `boot.html`, `package.json` and `scripts\`. To build from a fresh clone, copy
> this folder somewhere outside the project, run `npm install`, and point
> `ZENIN_SOURCE` at the project root.

```bash
npm start
```

```bash
npm run dist
```

The first runs it from source. The second produces
`dist\Zenin-Setup-1.0.0.exe` — a per-user installer, no administrator rights
needed.

---

## What the wrapper does

Four things, in this order, on every launch:

1. **Ollama.** Probes `127.0.0.1:11434`. If nothing answers it starts
   `ollama serve` itself and waits for it. If Ollama was already up — the tray
   app, usually — it is left alone, and left running on quit. If it cannot be
   started at all the app still opens: charts, the paper account and the journal
   do not need a model. Only chat and Auto mode do.

2. **A writable copy of the app.** The payload is copied to
   `%APPDATA%\Zenin\app` and run from there.

3. **The server.** `server.js` is forked under Electron's own Node with `PORT`
   set, so nothing needs Node installed on the machine. The port search starts
   at **3100**, not 3000, so a desktop app and a `npm start` in `D:\zenin2` never
   fight over a port. If the server dies it is restarted, up to three times.

4. **The window.** Opens once the server answers.

## Why it copies itself to %APPDATA%

The app writes its state next to its own source — `paper-account.json`,
`qwen-memory.json` and `qwen-drawings.json` are all `path.join(__dirname, …)`.
An installed program folder is the wrong home for a trading journal: it can be
read-only, and an uninstall would take the record with it.

Copying the payload to `%APPDATA%\Zenin\app` is what lets the app run
**unmodified**. `__dirname` is writable there, and the journal survives both
upgrades and uninstalls. Upgrades replace code only — these are never
overwritten once they exist:

```
paper-account.json    qwen-memory.json    qwen-drawings.json    brain-data\
```

The first install seeds them from whatever `D:\zenin2` held at build time, so
the desktop app starts with the account you already have. From that point the
two records are separate: trade in the desktop app and `D:\zenin2` will not see
it, and the reverse. They are two installs of one program, not one shared state.

## Layout

```
main.js                the whole wrapper — boot order and lifecycle
boot.html              the splash shown while services come up
app-src\               a synced copy of D:\zenin2 (generated, do not edit)
scripts\sync-app.js    D:\zenin2 -> app-src, before every start and build
scripts\make-icon.js   draws build\icon.ico
scripts\build.js       sets the caches, syncs, draws the icon, runs the build
.cache\                Electron and electron-builder downloads stay in here
dist\                  the installer
```

`app-src\` is a copy, and `sync-app.js` overwrites it. Edit the real project in
`D:\zenin2`; `npm start` and `npm run dist` both re-sync first, so the packaged
app is always the current project.

## Requirements

- **Ollama**, with a Qwen model pulled. The wrapper can start it but cannot
  install it.
- **Internet**, for the same reasons the web version needs it: the TradingView
  widget, the lightweight-charts library, and the price feeds.
- The textbook vault is read from `%USERPROFILE%\Documents\Obsidian Vault\teach
  qwen basics\all basics of trading`, exactly as before. `TRADING_NOTES`
  overrides it.
- Node is **not** required — the packaged app brings its own.

## The Python brain

`brain\` is packaged too, but nothing starts it: no Node code calls it, so it is
a tool, not a service. It works from the data folder, against the desktop app's
own journal:

```bash
python -m brain reflect
```

Open that folder from the app's **Data → Open Data Folder** menu.

## Troubleshooting

**Data → Open Log File** has the whole boot sequence and everything the server
printed, at `%APPDATA%\Zenin\zenin.log`.

| symptom | cause |
| --- | --- |
| Window opens, chat says the model is unreachable | Ollama is not running and could not be started — start it and use View → Reload |
| Charts blank, prices missing | no internet; the widget and feeds are remote |
| "server did not answer" on start | port range 3100-3140 is full, or an antivirus blocked the fork — see the log |
