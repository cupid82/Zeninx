/**
 * Live quote for the charted symbol, shown in the strip above the chart.
 *
 * The chart widget is a cross-origin iframe and will not tell us its price, so
 * the number comes from /api/price on this origin — the same quotes the model
 * is given, which is the point: what you read here is what it read.
 */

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
