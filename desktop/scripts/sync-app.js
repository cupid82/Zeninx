/**
 * Copy the live project into app-src/, which is what gets packaged.
 *
 * The desktop build is a wrapper, not a fork: this script is the only place
 * the two are joined, and it runs before every dev start and every build, so
 * the packaged app is always the current project. D:\zenin2 is read, never
 * written.
 */

const fs = require('fs');
const path = require('path');

const SOURCE = process.env.ZENIN_SOURCE || 'D:\\zenin2';
const DEST = path.join(__dirname, '..', 'app-src');

/** Directories that are either build output, tooling, or regenerated. */
const SKIP_DIRS = new Set([
  '.git',
  '.vscode',
  '.claude',
  'node_modules',
  '__pycache__',
  'dist',
  '.cache',
]);

/** Files that never belong in a package. */
const skipFile = (name) =>
  name.endsWith('.pyc') || name.endsWith('.log') || name === '.DS_Store' || name === 'Thumbs.db';

let copied = 0;

function sync(src, dest) {
  fs.mkdirSync(dest, { recursive: true });

  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (SKIP_DIRS.has(entry.name)) continue;
      sync(path.join(src, entry.name), path.join(dest, entry.name));
      continue;
    }
    if (!entry.isFile() || skipFile(entry.name)) continue;

    const from = path.join(src, entry.name);
    const to = path.join(dest, entry.name);

    // Skip files that are already byte-identical, so repeat syncs are cheap
    // and mtimes stay stable.
    const a = fs.statSync(from);
    const b = fs.existsSync(to) ? fs.statSync(to) : null;
    if (b && b.size === a.size && b.mtimeMs >= a.mtimeMs) continue;

    fs.copyFileSync(from, to);
    copied += 1;
  }
}

/** Remove anything in app-src that no longer exists in the source. */
function prune(dest, src) {
  for (const entry of fs.readdirSync(dest, { withFileTypes: true })) {
    const here = path.join(dest, entry.name);
    const there = path.join(src, entry.name);
    if (fs.existsSync(there)) {
      if (entry.isDirectory()) prune(here, there);
      continue;
    }
    fs.rmSync(here, { recursive: true, force: true });
    console.log(`  removed  ${path.relative(DEST, here)}`);
  }
}

if (!fs.existsSync(path.join(SOURCE, 'server.js'))) {
  console.error(`\n  Source project not found: ${SOURCE}`);
  console.error('  Set ZENIN_SOURCE if it lives somewhere else.\n');
  process.exit(1);
}

sync(SOURCE, DEST);
if (fs.existsSync(DEST)) prune(DEST, SOURCE);

console.log(`  synced   ${SOURCE} -> app-src  (${copied} file${copied === 1 ? '' : 's'} updated)`);
