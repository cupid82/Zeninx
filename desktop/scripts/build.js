/**
 * Build the Windows installer.
 *
 * Everything the build downloads is pinned inside this folder — the Electron
 * binary, electron-builder's NSIS and code-sign tooling — so the whole desktop
 * build is self-contained in D:\zenin_desktop and nothing lands in a hidden
 * cache somewhere else on the machine.
 */

const { spawnSync } = require('child_process');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const CACHE = path.join(ROOT, '.cache');

const env = {
  ...process.env,
  ELECTRON_CACHE: path.join(CACHE, 'electron'),
  ELECTRON_BUILDER_CACHE: path.join(CACHE, 'electron-builder'),
};

function run(command, args) {
  const result = spawnSync(command, args, {
    cwd: ROOT,
    env,
    stdio: 'inherit',
    shell: process.platform === 'win32',
  });
  if (result.status !== 0) process.exit(result.status ?? 1);
}

run('node', ['scripts/sync-app.js']);
run('node', ['scripts/make-icon.js']);
run('npx', ['electron-builder', '--win', '--x64']);
