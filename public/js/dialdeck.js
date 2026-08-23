/**
 * The arithmetic of the deck, in the one file that both ends can load.
 *
 * Three things have to agree about what a set of dial readings adds up to: the
 * Python that registers the chart strategies, the Node server that merges the
 * news dials into them, and the browser that lets a reader switch individual
 * dials off and watch the needles move. The first has its own copy in
 * `brain/dials.py` and is pinned to this one by tests. The other two share
 * this file rather than each implementing the average, because two
 * implementations of "what does the deck say" that disagree by a tenth would
 * be almost impossible to notice and would put the Summary needle in a band it
 * does not belong in.
 *
 * It loads as a plain script in the page and as a CommonJS module in the
 * server, which is why it is written as an IIFE with an export at the bottom.
 *
 * THE RULES, and they are the same three the Python enforces:
 *
 *   1. An abstention is not a Neutral. A strategy that looked and had no
 *      opinion is excluded from every average; a strategy that said "neutral"
 *      is counted as a zero. Collapsing the two is how a deck ends up
 *      confident about a chart nobody could read.
 *
 *   2. The Summary is the mean of the CATEGORY scores, not of the votes.
 *      Fifteen indicators must not outvote seven structural reads by being
 *      more numerous. A category is one kind of evidence and gets one voice.
 *
 *   3. A switched-off dial is not evidence. It leaves its category's average
 *      entirely, and a category with nothing left switched on drops out of the
 *      Summary rather than sitting at zero.
 */

const DialDeck = (() => {
  const SUMMARY = 'Summary';

  /** The second tier, in the order the page draws them. */
  const CATEGORIES = ['Strategies', 'Indicators', 'News', 'Math', 'Other'];

  /**
   * The five bands, in score order, with the edges the brain scores against.
   * `to` is exclusive except on the last band. Kept identical to BANDS in
   * brain/dials.py — a reading here means what it means there, and both mean
   * what TradingView's own five bands mean.
   */
  const BANDS = [
    { from: -1.0, to: -0.5, label: 'Strong sell', tone: 'sell' },
    { from: -0.5, to: -0.1, label: 'Sell', tone: 'sell' },
    { from: -0.1, to: 0.1, label: 'Neutral', tone: 'flat' },
    { from: 0.1, to: 0.5, label: 'Buy', tone: 'buy' },
    { from: 0.5, to: 1.0, label: 'Strong buy', tone: 'buy' },
  ];

  const bandFor = (score) => BANDS.find((b) => score < b.to) || BANDS[BANDS.length - 1];
  const labelFor = (score) => bandFor(score).label;

  /** A reading counts only if it stated a direction. */
  const voted = (dial) =>
    dial && (dial.direction === 'buy' || dial.direction === 'sell' || dial.direction === 'neutral');

  function tally(name, votes) {
    const total = votes.reduce((sum, v) => sum + (Number(v.strength) || 0), 0);
    const score = votes.length ? total / votes.length : 0;

    return {
      name,
      score,
      label: labelFor(score),
      tone: bandFor(score).tone,
      counts: {
        buy: votes.filter((v) => v.direction === 'buy').length,
        neutral: votes.filter((v) => v.direction === 'neutral').length,
        sell: votes.filter((v) => v.direction === 'sell').length,
      },
      votes,
    };
  }

  /**
   * The whole deck from a flat list of readings.
   *
   * `isOn` decides which dials count; omit it and every dial that voted does.
   * The returned categories are always the full declared list in the declared
   * order, including the ones with nothing in them — the page draws a dial per
   * category and a deck that dropped an empty one would rearrange itself under
   * the reader between readings.
   */
  function aggregate(dials, isOn) {
    const on = typeof isOn === 'function' ? isOn : () => true;
    const all = Array.isArray(dials) ? dials : [];

    const categories = CATEGORIES.map((name) => {
      const mine = all.filter((d) => d.category === name);
      const counted = mine.filter((d) => voted(d) && on(d));

      return {
        ...tally(name, counted),
        // Everything in this category, however it turned out — the page needs
        // the silent ones to draw their switches.
        members: mine,
        silent: mine.filter((d) => !voted(d)),
        off: mine.filter((d) => voted(d) && !on(d)),
        reading: counted.length > 0,
      };
    });

    const live = categories.filter((c) => c.reading);
    const score = live.length ? live.reduce((sum, c) => sum + c.score, 0) / live.length : 0;

    const summary = {
      name: SUMMARY,
      score,
      label: labelFor(score),
      tone: bandFor(score).tone,
      counts: {
        buy: live.reduce((n, c) => n + c.counts.buy, 0),
        neutral: live.reduce((n, c) => n + c.counts.neutral, 0),
        sell: live.reduce((n, c) => n + c.counts.sell, 0),
      },
      reading: live.length > 0,
      categories: live.length,
    };

    return {
      summary,
      categories,
      counted: live.reduce((n, c) => n + c.votes.length, 0),
      silent: all.filter((d) => !voted(d)).length,
      off: all.filter((d) => voted(d) && !on(d)).length,
    };
  }

  /**
   * The deck as the block the model is handed.
   *
   * Built from the same aggregate the page is showing, so the reading in the
   * prompt is the reading on the screen — including which dials the reader
   * switched off. A model told about a dial that is not on screen would be
   * describing an instrument nobody is looking at.
   */
  function describe(deck, { symbol = '', interval = '', bars = 0, price = null } = {}) {
    const { summary, categories } = deck;

    if (!summary.reading) {
      return (
        'DIALS — no reading. Every dial is either switched off or had no opinion on this bar. ' +
        'Do not describe the dials as neutral or as showing anything at all; say that nothing was read.'
      );
    }

    const head =
      `DIALS — ${symbol}${interval ? ` on ${interval}` : ''}, read on the last bar` +
      `${bars ? ` of ${bars}` : ''}${price !== null && price !== undefined ? `, price ${price}` : ''}:`;

    const lines = [
      head,
      `- ${summary.name}: ${summary.label} (score ${summary.score >= 0 ? '+' : ''}${summary.score.toFixed(2)}; ` +
        `${summary.counts.buy} buy / ${summary.counts.neutral} neutral / ${summary.counts.sell} sell ` +
        `across ${summary.categories} categories)`,
    ];

    for (const category of categories) {
      if (!category.reading) {
        const why = category.members.length
          ? category.off.length
            ? 'every dial switched off'
            : 'no dial in it had an opinion'
          : 'nothing registered in it';
        lines.push(`- ${category.name}: no reading — ${why}`);
        continue;
      }

      lines.push(
        `- ${category.name}: ${category.label} (score ${category.score >= 0 ? '+' : ''}${category.score.toFixed(2)}; ` +
          `${category.counts.buy} buy / ${category.counts.neutral} neutral / ${category.counts.sell} sell)`,
      );
      for (const vote of category.votes) {
        lines.push(`    · ${vote.name}: ${vote.direction}${vote.note ? ` — ${vote.note}` : ''}`);
      }
    }

    if (deck.off) {
      lines.push(
        `${deck.off} dial(s) were switched off by the reader and are excluded from every average above.`,
      );
    }
    if (deck.silent) {
      lines.push(`${deck.silent} dial(s) had no opinion on this bar and are excluded as well.`);
    }

    return lines.join('\n');
  }

  return { SUMMARY, CATEGORIES, BANDS, bandFor, labelFor, aggregate, describe, voted };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = DialDeck;
