/**
 * TradingView chart bootstrap (left pane).
 *
 * Uses the hosted Advanced Real-Time Chart widget (tv.js), which is the same
 * charting engine as the Charting Library but comes with TradingView's own
 * live market data — no datafeed of your own required.
 *
 * Symbol comes from the URL hash so you can switch without any extra UI:
 *   http://localhost:3000/#OANDA:XAUUSD
 * You can also click any row in the watchlist, or use the widget's own search.
 */

const DEFAULT_SYMBOL = 'OANDA:XAUUSD';
const DEFAULT_INTERVAL = '15'; // minutes; also "1", "60", "D", "W"

/**
 * Watchlist. A "###" entry starts a named section in the widget's list.
 * Every ticker below was verified against TradingView's symbol search.
 */
const WATCHLIST = [
  '###CRYPTO',
  'CRYPTO:ADAUSD',
  'CRYPTO:BTCUSD',
  'CRYPTO:ETHUSD',
  'CRYPTO:SHIBUSD',
  'CRYPTO:SOLUSD',
  'CRYPTO:SUIUSD',
  'CRYPTO:XRPUSD',

  '###FOREX',
  'FX:EURUSD',
  'FX:GBPUSD',
  'OANDA:USDCNH',
  'FX_IDC:USDINR',
  'FX:USDJPY',
  'OANDA:XAUUSD',
];

function symbolFromHash() {
  const raw = decodeURIComponent(window.location.hash.replace(/^#/, '')).trim();
  return raw || DEFAULT_SYMBOL;
}

/**
 * The symbol the chat pane should treat as "the chart". Kept on `window` so
 * chat.js can read it without the two files importing each other.
 *
 * The widget is a cross-origin iframe, so the URL hash is the reliable source
 * of truth. Picking a symbol inside the widget's own search box does not update
 * the hash — see the postMessage listener below for the best-effort catch.
 */
let activeSymbol = symbolFromHash();
window.activeSymbol = () => activeSymbol;

/**
 * The widget posts messages to the parent page. The payload shape is not part
 * of TradingView's public API, so treat anything found here as a hint: only
 * accept messages from the widget's own origin, and only if the value actually
 * looks like a symbol.
 */
window.addEventListener('message', (e) => {
  if (!/(^|\.)tradingview\.com$/.test(new URL(e.origin).hostname)) return;

  let payload = e.data;
  if (typeof payload === 'string') {
    try {
      payload = JSON.parse(payload);
    } catch {
      return;
    }
  }

  const found = payload?.params?.symbol ?? payload?.symbol ?? payload?.data?.symbol;
  if (typeof found === 'string' && /^[A-Z0-9_.:]{2,24}$/i.test(found.trim())) {
    activeSymbol = found.trim().toUpperCase();
    window.dispatchEvent(new CustomEvent('symbolchange', { detail: activeSymbol }));
  }
});

function renderChart() {
  const container = document.getElementById('tv_chart');
  container.innerHTML = '';

  new TradingView.widget({
    container_id: 'tv_chart',
    symbol: symbolFromHash(),
    interval: DEFAULT_INTERVAL,
    autosize: true,
    timezone: 'Etc/UTC',
    locale: 'en',

    // Dark theme
    theme: 'dark',
    style: '1', // candles
    backgroundColor: '#0d1117',
    gridColor: 'rgba(255, 255, 255, 0.06)',
    toolbar_bg: '#0d1117',

    // Watchlist panel on the right edge of the chart
    watchlist: WATCHLIST,

    // Keep the chart full-featured, everything else out of the way
    allow_symbol_change: true,
    withdateranges: true,
    hide_side_toolbar: false,
    hide_top_toolbar: false,
    save_image: false,
    enable_publishing: false,
    details: false,
    hotlist: false,
    calendar: false,

    support_host: 'https://www.tradingview.com',
  });
}

renderChart();

// Re-render when the #SYMBOL in the URL changes.
window.addEventListener('hashchange', () => {
  activeSymbol = symbolFromHash();
  window.dispatchEvent(new CustomEvent('symbolchange', { detail: activeSymbol }));
  renderChart();
});

/* ---- Draggable split between chart and chat ---- */

(function initDivider() {
  const divider = document.getElementById('divider');
  const chartPane = document.getElementById('chart-pane');
  let dragging = false;

  divider.addEventListener('mousedown', (e) => {
    dragging = true;
    document.body.classList.add('dragging');
    e.preventDefault();
  });

  window.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const pct = Math.min(85, Math.max(15, (e.clientX / window.innerWidth) * 100));
    chartPane.style.flex = `0 0 ${pct}%`;
  });

  window.addEventListener('mouseup', () => {
    dragging = false;
    document.body.classList.remove('dragging');
  });
})();
