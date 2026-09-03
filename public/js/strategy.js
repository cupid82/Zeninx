/**
 * Strategy mode — the playbook, and Google reading it with you.
 *
 * The list is names. That is deliberate: a strategy is not a summary you skim
 * from a sidebar, and a one-line gloss beside twenty names is how you end up
 * trading something you never read. Open one and you get all of it — idea,
 * entry, stop, target, invalidation, the timeframes it applies to, and the
 * places its own source contradicts itself.
 *
 * Google sits under whichever document is open and is given that document and
 * nothing else. Three messages per press, no transcript carried between
 * strategies — the same rule Dials mode follows, for the same reason: a
 * conversation that remembers the last strategy will happily answer about this
 * one using the last one's stop rule, and it will sound completely confident
 * doing it.
 *
 * The one hard instruction in the prompt is that the document is the authority.
 * A 4B model has read a great deal of generic trading content and will pattern-
 * match "order block" onto whatever it saw most often; the whole reason these
 * notes were written down is that the details are not generic.
 */

const el = (id) => document.getElementById(id);

const listEl = el('list');
const detailEl = el('detail');
const statusEl = el('status');
const countEl = el('count');
const filterEl = el('filter');

const SAVED = 'strategy-mode-open';

/* ---------------- state ---------------- */

let library = [];       // the light list from /api/strategies
let open = null;        // the full document currently rendered
let filter = '';
let asking = false;     // one model call at a time

/* ---------------- helpers ---------------- */

const esc = (value) =>
  String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[c]);

function setStatus(text, state) {
  statusEl.textContent = text;
  statusEl.dataset.state = state;
}

/**
 * The little markdown these documents actually use — bullets, numbered steps,
 * `code`, **bold**, tables and paragraphs.
 *
 * A markdown library would be a dependency for five constructs, and this file
 * is the only consumer. Everything is escaped before any markup is added, so a
 * document is text on disk that can never become markup in the page.
 */
function render(markdown) {
  const inline = (text) =>
    esc(text)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/(^|[\s(])\*([^*\n]+)\*/g, '$1<em>$2</em>');

  // What each block branch below actually consumes. The paragraph branch tests
  // against exactly these, which matters more than it looks: a looser test —
  // "starts with * or -" — stops a line like `**Marking rule:** …` from being
  // claimed by any branch at all, and a paragraph loop that consumes nothing
  // never advances. That is a hung tab, not a mis-rendered one.
  const BULLET = /^\s*[-*]\s+/;
  const ORDERED = /^\s*\d+[.)]\s+/;
  const QUOTE = /^\s*>/;
  const ROW = /^\s*\|/;
  const startsBlock = (line) =>
    BULLET.test(line) || ORDERED.test(line) || QUOTE.test(line) || ROW.test(line);

  const out = [];
  const lines = markdown.split(/\r?\n/);
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Table: a header row, a separator of dashes, then rows.
    if (ROW.test(line) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] || '')) {
      const cells = (row) =>
        row.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());

      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(cells(lines[i++]));

      out.push(
        '<div class="strat-table-wrap"><table class="strat-table"><thead><tr>' +
          head.map((c) => `<th>${inline(c)}</th>`).join('') +
          '</tr></thead><tbody>' +
          rows
            .map((row) => `<tr>${row.map((c) => `<td>${inline(c)}</td>`).join('')}</tr>`)
            .join('') +
          '</tbody></table></div>',
      );
      continue;
    }

    if (BULLET.test(line)) {
      const items = [];
      while (i < lines.length && BULLET.test(lines[i])) {
        items.push(lines[i++].replace(BULLET, ''));
      }
      out.push(`<ul>${items.map((t) => `<li>${inline(t)}</li>`).join('')}</ul>`);
      continue;
    }

    if (ORDERED.test(line)) {
      const items = [];
      while (i < lines.length && ORDERED.test(lines[i])) {
        items.push(lines[i++].replace(ORDERED, ''));
      }
      out.push(`<ol>${items.map((t) => `<li>${inline(t)}</li>`).join('')}</ol>`);
      continue;
    }

    if (QUOTE.test(line)) {
      const quoted = [];
      while (i < lines.length && QUOTE.test(lines[i])) {
        quoted.push(lines[i++].replace(/^\s*>\s?/, ''));
      }
      out.push(`<blockquote>${inline(quoted.join(' '))}</blockquote>`);
      continue;
    }

    if (!line.trim()) {
      i += 1;
      continue;
    }

    // A table row that had no separator under it lands here rather than in the
    // table branch. Take it as prose so the line is still consumed.
    const para = [lines[i++]];
    while (i < lines.length && lines[i].trim() && !startsBlock(lines[i])) {
      para.push(lines[i++]);
    }
    out.push(`<p>${inline(para.join(' '))}</p>`);
  }

  return out.join('');
}

/* ---------------- the list ---------------- */

/**
 * The teacher, not the individual lecture.
 *
 * `source` is precise on purpose — "ICT 2024 Mentorship — Lectures 16, 19" is
 * what you want inside a document, so a claim can be traced back. As a group
 * heading it is useless: every document would head its own group and the list
 * would be grouped by nothing. So the heading is the part before the citation.
 */
const teacherOf = (source) =>
  String(source || 'Unsourced')
    .split(/\s+[—–-]\s+/)[0]
    .replace(/\s*\(.*$/, '')
    .trim() || 'Unsourced';

/**
 * Names, grouped by where they were taught.
 *
 * Grouping by source rather than by tag because the source is what decides
 * whether two documents can be mixed: these came from different people with
 * genuinely different definitions of the same words, and a group heading is the
 * cheapest way to keep that visible. Doctrine leads, because those two apply to
 * everything below them.
 */
function renderList() {
  const wanted = filter.trim().toLowerCase();
  const shown = wanted
    ? library.filter((s) =>
        [s.name, s.title, s.source, ...(s.tags || []), ...(s.markets || [])]
          .join(' ')
          .toLowerCase()
          .includes(wanted),
      )
    : library;

  countEl.textContent = wanted
    ? `${shown.length} of ${library.length}`
    : `${library.length} ${library.length === 1 ? 'strategy' : 'strategies'}`;

  if (!shown.length) {
    listEl.innerHTML = `<p class="strat-empty">${
      library.length ? 'Nothing matches that.' : 'No documents in brain-data/strategies/ yet.'
    }</p>`;
    return;
  }

  const groups = new Map();
  for (const strategy of shown) {
    const key = teacherOf(strategy.source);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(strategy);
  }

  // Doctrine first — it gates every setup under it — then the rest by size, so
  // the methods with the most worked out sit near the top.
  const ordered = [...groups].sort(([a, ax], [b, bx]) => {
    const rank = (name) => (/^doctrine/i.test(name) ? 0 : 1);
    return rank(a) - rank(b) || bx.length - ax.length || a.localeCompare(b);
  });

  listEl.innerHTML = ordered
    .map(
      ([source, items]) => `
      <div class="strat-group">
        <h3 class="strat-group-name">${esc(source)}</h3>
        ${items
          .map(
            (s) => `
          <button type="button" class="strat-item${
            open && open.name === s.name ? ' current' : ''
          }" data-name="${esc(s.name)}">
            <span class="strat-item-name">${esc(s.title || s.name)}</span>
            ${
              s.verdict && s.verdict.trades
                ? `<span class="strat-item-record">${s.verdict.trades} traded</span>`
                : ''
            }
          </button>`,
          )
          .join('')}
      </div>`,
    )
    .join('');

  for (const button of listEl.querySelectorAll('[data-name]')) {
    button.addEventListener('click', () => show(button.dataset.name));
  }
}

/* ---------------- the document ---------------- */

async function show(name) {
  detailEl.innerHTML = '<div class="strat-placeholder"><p>opening…</p></div>';

  let payload;
  try {
    payload = await (await fetch(`/api/strategies?name=${encodeURIComponent(name)}`)).json();
  } catch (err) {
    detailEl.innerHTML = `<div class="strat-placeholder"><p>⚠ ${esc(err.message)}</p></div>`;
    return;
  }

  if (payload.error) {
    detailEl.innerHTML = `<div class="strat-placeholder"><p>⚠ ${esc(payload.error)}</p></div>`;
    return;
  }

  open = { ...payload.strategy, prompt: payload.prompt };
  try {
    localStorage.setItem(SAVED, open.name);
  } catch {
    // Private browsing. Losing which document was open is not worth handling.
  }

  const listed = library.find((s) => s.name === open.name);
  const verdict = listed?.verdict;

  const chips = [
    ...(open.markets.length ? open.markets : ['any market']),
    ...open.timeframes,
    ...open.tags,
  ];

  detailEl.innerHTML = `
    <article class="strat-doc">
      <header class="strat-head">
        <h2>${esc(open.title || open.name)}</h2>
        ${open.source ? `<p class="strat-source">${esc(open.source)}</p>` : ''}
        <div class="strat-chips">
          ${chips.map((c) => `<span class="strat-chip">${esc(c)}</span>`).join('')}
        </div>
      </header>

      ${
        verdict && verdict.trades
          ? `<p class="strat-record"><b>${verdict.trades}</b> trade${
              verdict.trades === 1 ? '' : 's'
            } taken under this ·
             ${Number(verdict.expectancy_r ?? 0) >= 0 ? '+' : ''}${Number(
              verdict.expectancy_r ?? 0,
            ).toFixed(3)}R each ·
             ${esc(verdict.verdict || '')}</p>`
          : `<p class="strat-record none">No trades tagged
             <code>${esc(open.setup_tags[0])}</code> yet — nothing measured, so nothing proven.</p>`
      }

      ${open.sections
        .map(
          (section) => `
        <section class="strat-section">
          <h3>${esc(section.heading)}</h3>
          ${render(section.content)}
        </section>`,
        )
        .join('')}

      <section class="strat-ask">
        <h3><span class="g-mark" aria-hidden="true"></span>Ask Google about this</h3>
        <p class="strat-ask-note">
          It is given this document and only this document. It is told the document wins over
          anything it thinks it already knows — which matters, because half these terms mean
          something different in the notes than they do in the average YouTube video.
        </p>

        <div class="strat-ask-row">
          <button type="button" class="strat-preset" data-ask="teach">Teach me this</button>
          <button type="button" class="strat-preset" data-ask="spot">How do I spot it?</button>
          <button type="button" class="strat-preset" data-ask="fail">When does it fail?</button>
          <button type="button" class="strat-preset" data-ask="quiz">Quiz me</button>
        </div>

        <form class="strat-ask-form" id="ask-form">
          <input type="text" id="ask-input" placeholder="or ask your own question about it…"
                 autocomplete="off" />
          <button type="submit">Ask</button>
        </form>

        <div class="strat-answer" id="answer"></div>
      </section>
    </article>`;

  for (const button of detailEl.querySelectorAll('[data-ask]')) {
    button.addEventListener('click', () => ask(PRESETS[button.dataset.ask]));
  }

  el('ask-form').addEventListener('submit', (event) => {
    event.preventDefault();
    const question = el('ask-input').value.trim();
    if (question) ask(question);
  });

  renderList();
  detailEl.scrollTop = 0;
}

/* ---------------- google ---------------- */

const PRESETS = {
  teach:
    'Teach me this strategy from scratch, in your own words. Walk through it in the order it ' +
    'happens on a chart: what has to be true before I look, what I am waiting to see, what ' +
    'triggers the entry, where the stop goes and why there, and where I am aiming. Be concrete.',
  spot:
    'Describe exactly what this looks like on a chart, candle by candle, so I could recognise ' +
    'it live. What is the first thing that would make me look, and what is the last thing that ' +
    'has to happen before I can act?',
  fail:
    'What makes this strategy fail? Cover both cases separately: the trade that simply loses, ' +
    'and the condition under which the setup does not apply at all and I should not be looking ' +
    'for it. If the document lists things its own source never defined, say which they are and ' +
    'why they matter.',
  quiz:
    'Quiz me on this strategy. Ask me five questions one at a time, hardest last, covering the ' +
    'entry trigger, the stop, the target and the invalidation. Ask the first question now and ' +
    'wait — do not give me the answers.',
};

const INSTRUCTIONS = {
  role: 'system',
  content:
    'You are helping a trader study one specific strategy from their own notes.\n\n' +
    'The STRATEGY DOCUMENT in the next message is the authority. It was written from a ' +
    'specific source and its definitions override anything you have seen elsewhere — many of ' +
    'these terms (order block, fair value gap, turtle soup, displacement, absorption) are used ' +
    'differently by different teachers, and the document says which meaning applies here. ' +
    'Never substitute a more familiar definition.\n\n' +
    'Answer only from the document. If it does not say something, say plainly that it does not ' +
    'say — do not fill the gap. Where the document itself records that its source left a term ' +
    'undefined or contradicted itself, treat that as important information rather than a flaw ' +
    'to smooth over: those are exactly the places the trader has to make their own decision.\n\n' +
    'Invent no prices, no percentages, no win rates and no backtest results. Quote numbers only ' +
    'where the document states them.\n\n' +
    'Be direct and concrete. Short paragraphs, no preamble. You are not a financial adviser: ' +
    'explain how the method is supposed to work, and do not tell the user to place a trade.',
};

/** Google reasons before answering; strip it, and report while it is at it. */
function splitThinking(raw) {
  let text = raw.replace(/<think>[\s\S]*?<\/think>/g, '');
  const at = text.indexOf('<think>');
  let thinking = false;
  if (at !== -1) {
    thinking = true;
    text = text.slice(0, at);
  }
  return { text: text.trim(), thinking };
}

/**
 * One streamed call about the open document.
 *
 * Three messages, no history: the standing instructions, this document, and the
 * question. Nothing from a previous strategy survives, which is the only way to
 * be sure an answer about the turtle soup is not quietly using the absorption
 * document's stop rule.
 */
async function ask(question) {
  if (!open || asking) return;
  asking = true;

  const answer = el('answer');
  answer.innerHTML =
    `<p class="strat-question">${esc(question)}</p>` +
    '<div class="strat-answer-body"><span class="thinking">thinking…</span></div>';

  const body = answer.querySelector('.strat-answer-body');
  setStatus('asking Google…', 'busy');

  let raw = '';
  let reasoning = false;

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        messages: [
          INSTRUCTIONS,
          { role: 'system', content: `STRATEGY DOCUMENT\n\n${open.prompt}` },
          { role: 'user', content: question },
        ],
      }),
    });
    if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.trim()) continue;
        let chunk;
        try {
          chunk = JSON.parse(line);
        } catch {
          continue;
        }
        if (chunk.error) throw new Error(chunk.error);

        raw += chunk.message?.content ?? '';
        if (chunk.message?.thinking) reasoning = true;

        const { text, thinking } = splitThinking(raw);
        if (text) body.innerHTML = render(text);
        else if (thinking || reasoning) body.innerHTML = '<span class="thinking">thinking…</span>';
      }
    }

    const final = splitThinking(raw).text;
    body.innerHTML = final ? render(final) : '<p>(empty response)</p>';
    setStatus('local', 'idle');
  } catch (err) {
    body.innerHTML = `<p class="strat-error">⚠ ${esc(err.message)}</p>`;
    setStatus('error', 'error');
  } finally {
    asking = false;
    const input = el('ask-input');
    if (input) input.value = '';
  }
}

/* ---------------- boot ---------------- */

filterEl.addEventListener('input', () => {
  filter = filterEl.value;
  renderList();
});

(async function boot() {
  let payload;
  try {
    payload = await (await fetch('/api/strategies')).json();
  } catch (err) {
    listEl.innerHTML = `<p class="strat-empty">⚠ ${esc(err.message)}</p>`;
    return;
  }

  library = payload.strategies || [];
  renderList();

  if (!library.length) {
    detailEl.innerHTML = `
      <div class="strat-placeholder">
        <h2>Nothing here yet</h2>
        <p>
          Strategy documents live in <code>${esc(payload.dir || 'brain-data/strategies')}</code>,
          one markdown file each. Scaffold one with
          <code>python -m brain new "your strategy name"</code>.
        </p>
        ${payload.error ? `<p>⚠ ${esc(payload.error)}</p>` : ''}
      </div>`;
    return;
  }

  // Reopen whatever was last being read. Studying a playbook is something you
  // come back to, and landing on the placeholder every time is friction.
  let last = null;
  try {
    last = localStorage.getItem(SAVED);
  } catch {
    last = null;
  }
  if (last && library.some((s) => s.name === last)) show(last);
})();
