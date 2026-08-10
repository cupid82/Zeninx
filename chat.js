/**
 * Chat client for the local Qwen model (right pane).
 *
 * Talks to /api/chat on this same origin, which server.js proxies to Ollama at
 * 127.0.0.1:11434. Going through the proxy avoids browser CORS restrictions on
 * the Ollama port entirely.
 */

const messagesEl = document.getElementById('messages');
const formEl = document.getElementById('composer');
const inputEl = document.getElementById('input');
const sendEl = document.getElementById('send');
const statusEl = document.getElementById('status');

/** Full conversation sent to the model each turn. */
const history = [
  {
    role: 'system',
    content:
      'You are a concise trading assistant embedded next to a live TradingView chart. ' +
      'Answer briefly and directly.\n\n' +
      'You DO have live market prices. Whenever a question touches the market, the server ' +
      'fetches current quotes and puts them in a "LIVE MARKET DATA" system message just ' +
      'before the user turn. Read your numbers from that block and quote them exactly. ' +
      'Never state a price from memory — your training data is stale and prices move. ' +
      'If the block is missing or a symbol shows as unavailable, say the quote could not ' +
      'be fetched rather than guessing.\n\n' +
      'Include the symbol and the time the quote was taken when you give a price. ' +
      'You are not a financial adviser: describe what the market is doing, and do not ' +
      'tell the user to buy or sell.',
  },
];

/**
 * qwen3 reasons before answering. Ollama streams that on a separate
 * `message.thinking` field, but older builds inline it as <think>…</think> in
 * the content — handle both, and report whether the model is mid-thought.
 */
function splitThinking(raw) {
  let text = raw.replace(/<think>[\s\S]*?<\/think>/g, '');
  const open = text.indexOf('<think>');
  let thinking = false;
  if (open !== -1) {
    thinking = true;
    text = text.slice(0, open);
  }
  return { text: text.trim(), thinking };
}

function addBubble(role, text = '') {
  const el = document.createElement('div');
  el.className = `msg ${role}`;
  el.textContent = text;
  messagesEl.appendChild(el);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return el;
}

function setStatus(text, state) {
  statusEl.textContent = text;
  statusEl.dataset.state = state;
}

function setBusy(busy) {
  sendEl.disabled = busy;
  inputEl.disabled = busy;
  if (busy) setStatus('thinking…', 'busy');
}

async function send(prompt) {
  addBubble('user', prompt);
  history.push({ role: 'user', content: prompt });

  const bubble = addBubble('assistant');
  setBusy(true);

  let raw = '';
  let reasoning = false;
  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      // The symbol on screen, so "what's this trading at?" resolves server-side.
      body: JSON.stringify({ messages: history, symbol: window.activeSymbol?.() }),
    });

    if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    // Ollama streams newline-delimited JSON.
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop(); // keep the trailing partial line

      for (const line of lines) {
        if (!line.trim()) continue;
        let chunk;
        try {
          chunk = JSON.parse(line);
        } catch {
          continue; // ignore malformed fragments
        }
        if (chunk.error) throw new Error(chunk.error);

        raw += chunk.message?.content ?? '';
        if (chunk.message?.thinking) reasoning = true;

        const { text, thinking } = splitThinking(raw);
        if (text) {
          bubble.textContent = text;
        } else if (thinking || reasoning) {
          bubble.innerHTML = '<span class="thinking">thinking…</span>';
        }
        messagesEl.scrollTop = messagesEl.scrollHeight;
      }
    }

    const { text } = splitThinking(raw);
    bubble.textContent = text || '(empty response)';
    history.push({ role: 'assistant', content: text });
    setStatus('local', 'idle');
  } catch (err) {
    bubble.textContent = `⚠ ${err.message}`;
    setStatus('error', 'error');
  } finally {
    setBusy(false);
    inputEl.focus();
  }
}

formEl.addEventListener('submit', (e) => {
  e.preventDefault();
  const prompt = inputEl.value.trim();
  if (!prompt) return;
  inputEl.value = '';
  inputEl.style.height = 'auto';
  send(prompt);
});

// Enter sends, Shift+Enter makes a newline.
inputEl.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    formEl.requestSubmit();
  }
});

// Grow the textarea with its content.
inputEl.addEventListener('input', () => {
  inputEl.style.height = 'auto';
  inputEl.style.height = `${inputEl.scrollHeight}px`;
});

// Show which model the proxy actually resolved.
fetch('/api/model')
  .then((r) => r.json())
  .then((d) => {
    if (d.model) document.getElementById('model-name').textContent = d.model;
  })
  .catch(() => setStatus('ollama offline', 'error'));

/* ---- Live quote for the charted symbol, in the chat header ---- */

const quoteEl = document.getElementById('quote');
const QUOTE_REFRESH_MS = 15_000;

async function refreshQuote() {
  const symbol = window.activeSymbol?.();
  if (!symbol || document.hidden) return;

  try {
    const res = await fetch(`/api/price?symbols=${encodeURIComponent(symbol)}`);
    const quote = (await res.json()).quotes?.[0];

    if (!quote || quote.error) {
      quoteEl.textContent = '';
      quoteEl.dataset.dir = '';
      return;
    }

    const pct = Number(quote.changePct);
    quoteEl.textContent = Number.isFinite(pct)
      ? `${quote.symbol} ${quote.display}  ${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`
      : `${quote.symbol} ${quote.display}`;
    quoteEl.dataset.dir = Number.isFinite(pct) ? (pct >= 0 ? 'up' : 'down') : '';
    quoteEl.title = `${quote.name || quote.symbol} · via ${quote.source} · ${quote.asOf}`;
  } catch {
    quoteEl.textContent = '';
    quoteEl.dataset.dir = '';
  }
}

refreshQuote();
setInterval(refreshQuote, QUOTE_REFRESH_MS);
window.addEventListener('symbolchange', refreshQuote);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refreshQuote();
});

inputEl.focus();