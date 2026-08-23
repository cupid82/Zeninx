/**
 * The strategy library — the documents Strategy mode shows and Qwen studies.
 *
 * The files live in `brain-data/strategies/` because that is where
 * brain/strategies.py already looks: one markdown document per strategy,
 * frontmatter then `## Heading` sections. Writing them there means a strategy
 * is a strategy in both halves of the app at once — the browser reads it here,
 * and the brain parses the same file to attach real trades to it through
 * `setup_tags` and score it.
 *
 * This module deliberately re-implements the parse rather than proxying
 * `/api/brain/strategies`. The brain is Python, it is optional, and it can be
 * down; a mode whose entire content vanishes because an interpreter did not
 * start is a bad mode. So Node owns reading the folder, and the brain's verdict
 * is layered on top when it happens to be up — the documents always render.
 *
 * The frontmatter grammar is the flat subset brain/strategies.py accepts —
 * `key: value` and `key: [a, b, c]` — kept identical on purpose. If the two
 * parsers disagreed about what a document says, the page and the score would be
 * describing different strategies.
 */

const fs = require('fs/promises');
const path = require('path');
const { ROOT } = require('./paths');

/** Same default as brain/config.py: brain-data/strategies under the project. */
const DIR =
  process.env.ZENIN_STRATEGIES ||
  path.join(process.env.ZENIN_BRAIN || path.join(ROOT, 'brain-data'), 'strategies');

const FRONTMATTER = /^---\s*\r?\n([\s\S]*?)\r?\n---\s*\r?\n?/;
const HEADING = /^##+\s+(.+?)\s*$/gm;

/** `[a, b]` -> array, `true`/`false` -> boolean, anything else -> trimmed string. */
function parseScalar(raw) {
  const value = raw.trim();

  if (value.startsWith('[') && value.endsWith(']')) {
    const inner = value.slice(1, -1).trim();
    if (!inner) return [];
    return inner
      .split(',')
      .map((item) => item.trim().replace(/^["']|["']$/g, ''))
      .filter(Boolean);
  }

  if (/^(true|false)$/i.test(value)) return value.toLowerCase() === 'true';

  return value.replace(/^["']|["']$/g, '');
}

function parseFrontmatter(text) {
  const match = FRONTMATTER.exec(text);
  if (!match) return { meta: {}, body: text };

  const meta = {};
  for (const line of match[1].split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith('#') || !trimmed.includes(':')) continue;
    const at = trimmed.indexOf(':');
    meta[trimmed.slice(0, at).trim().toLowerCase()] = parseScalar(trimmed.slice(at + 1));
  }

  return { meta, body: text.slice(match[0].length) };
}

/** `## Heading` blocks, in document order, so the page can render them as written. */
function splitSections(body) {
  const heads = [...body.matchAll(HEADING)];

  return heads
    .map((head, i) => ({
      heading: head[1].trim(),
      content: body.slice(head.index + head[0].length, heads[i + 1]?.index ?? body.length).trim(),
    }))
    .filter((section) => section.content);
}

const asList = (value) => {
  if (value == null) return [];
  if (Array.isArray(value)) return value.map((v) => String(v).trim()).filter(Boolean);
  return String(value)
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
};

/**
 * Strip the HTML comments a document may carry.
 *
 * The example document explains its own format inside `<!-- -->`, which is
 * useful to a person editing the file and pure noise in a prompt — the model
 * does not need to be told what `setup_tags` is for.
 */
const stripComments = (text) => text.replace(/<!--[\s\S]*?-->/g, '').trim();

function parseStrategy(file, text) {
  const { meta, body } = parseFrontmatter(text);
  const clean = stripComments(body);
  const name = String(meta.name || path.basename(file, '.md')).trim();

  // Matching the Python default: a document with no setup_tags still gets one,
  // so a trade the model tags with the strategy's own name still lands on it.
  const setupTags = asList(meta.setup_tags).length ? asList(meta.setup_tags) : [name];

  return {
    name,
    file: path.basename(file),
    title: String(meta.title || '').trim() || name,
    source: String(meta.source || '').trim(),
    markets: asList(meta.markets).map((m) => m.toUpperCase()),
    timeframes: asList(meta.timeframes),
    tags: asList(meta.tags),
    setup_tags: setupTags.map((t) => t.toLowerCase()),
    sections: splitSections(clean),
    body: clean,
  };
}

/**
 * Every document in the folder, by filename.
 *
 * One unreadable file must not empty the whole mode, so a failed parse is
 * skipped rather than thrown — the same call the Python side makes.
 */
async function all() {
  let names;
  try {
    names = (await fs.readdir(DIR)).filter((n) => n.toLowerCase().endsWith('.md')).sort();
  } catch (err) {
    return { dir: DIR, ok: false, error: err.message, strategies: [] };
  }

  const strategies = [];
  for (const name of names) {
    const file = path.join(DIR, name);
    try {
      strategies.push(parseStrategy(file, await fs.readFile(file, 'utf8')));
    } catch {
      continue;
    }
  }

  return { dir: DIR, ok: true, strategies };
}

/** One document by `name` (frontmatter name or file stem), or null. */
async function get(name) {
  const wanted = String(name || '').toLowerCase();
  const { strategies } = await all();
  return (
    strategies.find((s) => s.name.toLowerCase() === wanted) ||
    strategies.find((s) => s.file.replace(/\.md$/i, '').toLowerCase() === wanted) ||
    null
  );
}

/**
 * The whole document as one block for the prompt.
 *
 * Sections are re-emitted rather than the raw file being pasted in: the
 * frontmatter is machine metadata and spending a 4B model's context on
 * `setup_tags: [...]` buys nothing. What the model gets is the prose, the
 * markets and the timeframes — the things it has to reason with.
 */
function asPrompt(strategy) {
  const head = [
    `STRATEGY: ${strategy.name}`,
    strategy.title !== strategy.name ? `Also called: ${strategy.title}` : '',
    strategy.source ? `Taught in: ${strategy.source}` : '',
    strategy.markets.length ? `Markets: ${strategy.markets.join(', ')}` : 'Markets: any',
    strategy.timeframes.length ? `Timeframes: ${strategy.timeframes.join(', ')}` : '',
  ]
    .filter(Boolean)
    .join('\n');

  const sections = strategy.sections
    .map((section) => `${section.heading.toUpperCase()}\n${section.content}`)
    .join('\n\n');

  return `${head}\n\n${sections}`;
}

module.exports = { DIR, all, get, asPrompt, parseStrategy };
