/**
 * Qwen's textbook — the "all basics of trading" vault, indexed for retrieval.
 *
 * The corpus is ~430 KB across 28 notes. A 4B model has nowhere near the
 * context to hold it, and stuffing retrieved chunks in would crowd out the
 * thing that actually matters at decision time: the chart read. So it is split
 * two ways.
 *
 *   DOCTRINE — a compact card distilled from the notes that govern a trading
 *   decision (22 risk, 23b paper trading, 16b drawing tools). Always injected.
 *   These are the rules the model must not get wrong, so they are never left
 *   to retrieval luck.
 *
 *   LOOKUP — everything else, searched on demand. The model asks for a topic
 *   in its reply ("look_up": "ATR sizing") and the matching section is injected
 *   into the NEXT run. One section at a time, so the budget stays bounded.
 *
 * Notes are read from disk each session start and split on "## " headings,
 * which the corpus uses consistently.
 */

const fs = require('fs/promises');
const os = require('os');
const path = require('path');

/** Override with TRADING_NOTES if your vault lives somewhere else. */
const VAULT =
  process.env.TRADING_NOTES ||
  path.join(os.homedir(), 'Documents', 'Obsidian Vault', 'teach qwen basics', 'all basics of trading');

/** Chars of a section to inject — roughly 600 tokens, one section per run. */
const MAX_SECTION = 2400;

/** { id, title, heading, text, haystack }[] */
let sections = [];
let notes = [];
let loadError = null;

/** Words too common in a trading corpus to discriminate between sections. */
const STOP = new Set([
  'the', 'a', 'an', 'and', 'or', 'of', 'to', 'in', 'is', 'it', 'that', 'this',
  'for', 'on', 'as', 'at', 'by', 'be', 'are', 'was', 'with', 'not', 'you',
  'your', 'from', 'what', 'how', 'when', 'which', 'if', 'do', 'does', 'can',
]);

function tokenise(text) {
  return String(text || '')
    .toLowerCase()
    .split(/[^a-z0-9%.:]+/)
    .filter((w) => w.length > 1 && !STOP.has(w));
}

/** Read and index the vault. Safe to call again to pick up edits. */
async function load() {
  try {
    const files = (await fs.readdir(VAULT)).filter((f) => f.endsWith('.md')).sort();
    if (!files.length) throw new Error('no .md notes found');

    const nextSections = [];
    const nextNotes = [];

    for (const file of files) {
      const raw = await fs.readFile(path.join(VAULT, file), 'utf8');
      const id = file.replace(/\.md$/, '');
      const title = (raw.match(/^title:\s*"?(.+?)"?\s*$/m) || [, id])[1];
      nextNotes.push({ id, title, file });

      // Split on "## " headings; everything before the first one is the intro.
      const parts = raw.split(/\n(?=##\s)/);
      for (const part of parts) {
        const heading = (part.match(/^##\s+(.+)$/m) || [, 'Overview'])[1].trim();
        const text = part.trim();
        if (text.length < 80) continue;

        nextSections.push({
          id,
          title,
          heading,
          text,
          // Heading and title repeated so a topical match outranks a passing mention.
          haystack: tokenise(`${title} ${heading} ${heading} ${title} ${text}`),
        });
      }
    }

    sections = nextSections;
    notes = nextNotes;
    loadError = null;
  } catch (err) {
    loadError = `${VAULT} — ${err.message}`;
    sections = [];
    notes = [];
  }

  return { ok: !loadError, notes: notes.length, sections: sections.length, error: loadError };
}

/**
 * Score sections against a query. Plain term-frequency with a rare-term bonus —
 * the corpus is small and topically separated enough that this beats the
 * complexity of anything heavier.
 */
function search(query, limit = 3) {
  const terms = [...new Set(tokenise(query))];
  if (!terms.length || !sections.length) return [];

  const docFreq = new Map();
  for (const term of terms) {
    docFreq.set(term, sections.filter((s) => s.haystack.includes(term)).length || 1);
  }

  return sections
    .map((section) => {
      let score = 0;
      for (const term of terms) {
        const hits = section.haystack.filter((w) => w === term).length;
        if (!hits) continue;
        // Rarer terms are worth more; repeated hits saturate.
        score += Math.log(1 + hits) * Math.log(sections.length / docFreq.get(term));
      }
      return { section, score };
    })
    .filter((r) => r.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
    .map(({ section, score }) => ({
      id: section.id,
      title: section.title,
      heading: section.heading,
      score: Number(score.toFixed(2)),
      text: section.text.slice(0, MAX_SECTION),
    }));
}

/** The best-matching section, formatted for injection. Null if nothing matched. */
function lookup(query) {
  const [best] = search(query, 1);
  if (!best) return null;

  return [
    `--- FROM YOUR TEXTBOOK: ${best.id} § ${best.heading} ---`,
    `(you asked to look up "${String(query).slice(0, 80)}")`,
    '',
    best.text,
  ].join('\n');
}

/**
 * The always-injected rules, distilled from the corpus. Every line here is
 * from a note — 22 (risk), 23b (paper trading), 16b (drawing tools), 11/17
 * (indicators), 00 (the standing warning). These are the ones that must not be
 * left to retrieval, because getting them wrong corrupts the journal itself.
 */
const DOCTRINE = `TRADING DOCTRINE — from your textbook. These are not suggestions.

RISK (note 22)
- R is the currency you risk on a trade: R = |Entry − Stop| × Size × value per point.
- Every result is stated as an R-multiple = P&L / R. A stop hit is −1.0R.
- Risk per trade is a fixed fraction of equity. 1% is standard, 2% is the ceiling.
- THE STOP COMES FIRST, THE SIZE SECOND. Never choose a stop to justify a size you
  already wanted — that turns defined risk into undefined risk silently.
- The stop goes where the idea is invalidated: beyond the swing that would prove you
  wrong, or k × ATR (k = 1.5 to 3.0), plus a buffer of 0.2–0.5 × ATR past the level,
  because stops resting exactly on an obvious level are the ones that get hit.
- A stop closer than 0.5 × ATR is inside normal noise and will not survive.
- R:R = |Target − Entry| / |Entry − Stop|. Breakeven win rate = 1 / (1 + R:R).
  At 2:1 you need to be right only 33% of the time.
- Expectancy = mean of all R-multiples. THIS is the number, not win rate. A 30%-win
  system at 4R payoff beats a 70%-win system at 0.5R. Win rate alone tells you nothing.
- Total open risk across positions stays under 6% of equity. Correlated pairs are one
  position, not several — EURUSD and GBPUSD do not diversify each other.

PAPER TRADING (note 23b)
- The journal is the product, not the trades. A trade you did not record produced nothing.
- Record stop and target BEFORE entry. A stop written after the fact is fiction.
- followed_rules is a separate field from P&L and they are judged independently.
  A profitable period of rule-breaking is the most damaging outcome there is, because
  the result reinforces the behaviour.
- Under 30 trades you may conclude NOTHING. 100+ before an expectancy estimate means
  anything. Twenty winners in a row is not evidence.
- Paper results flatter you by 20–50% versus live, entirely through fill optimism and
  unmodelled cost. Never present a paper result as what live would have done.

DRAWING (note 16b)
- Draw it before, never after. A level drawn before price arrives is a prediction that
  can be judged; drawn after, it is a description that can never be wrong.
- Rays, not infinite lines — a level has a birth date and did not act as resistance
  before it formed. Zones, not lines — a level is realistically 0.3–1.0 × ATR wide.
- Two points define any line. A trendline is evidence only at the THIRD touch, and only
  if it was drawn before that touch.
- Fewer than eight objects on a chart. Every object is a claim. Delete invalidated ones
  immediately — a broken level left up pollutes every future read.
- If you cannot name it, delete it. If it cannot become a number, it cannot be tested.

INDICATORS (notes 11, 17)
- Every indicator is a function of OHLCV. None of them contains information the price
  series does not already have.
- All smoothing costs lag. Noise reduction and delay are the same dial.
- "Overbought" does not mean "will fall". RSI sits above 70 for weeks in a strong trend.
- Indicators from the same family agree with each other by construction. Three momentum
  oscillators pointing the same way is one signal, not confluence.

THE STANDING WARNING (note 00)
Nothing in this material predicts price. Indicators describe the past, patterns describe
shapes already formed, statistics describe tendencies with wide variance. Compute,
explain and reason about the data — do not claim to forecast it. Confident prediction is
the most common failure mode in this domain, in humans and in models alike.`;

function status() {
  return {
    vault: VAULT,
    ok: !loadError,
    error: loadError,
    notes: notes.map((n) => n.id),
    sections: sections.length,
  };
}

module.exports = { load, search, lookup, status, DOCTRINE, VAULT };
