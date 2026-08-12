/**
 * The trade chart — candles this page draws itself, so trades can be drawn on
 * top of them.
 *
 * The TradingView widget next to it is a hosted, cross-origin iframe: it cannot
 * be read from and cannot be drawn on. There is no API on the free widget that
 * puts a line at a price. So a position's entry, stop and target — the three
 * numbers you most want to see against live price — can never appear on it.
 *
 * This renders the same candles the model reads (/api/candles, same 20s cache)
 * with Lightweight Charts, and hangs the account's own levels off them:
 *
 *   entry   solid, dashed while the order is still resting
 *   stop    red, moves when the model moves it
 *   target  green
 *   ▲ / ▼   markers where a trade opened and where it closed
 *
 * Levels are re-read every few seconds from /api/paper, so a stop the model
 * moves mid-trade slides on screen without a reload.
 */

(function () {
  const LIB = 'https://unpkg.com/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js';

  /** ms -> Lightweight Charts' UTCTimestamp, which is seconds. */
  const secs = (ms) => Math.floor(ms / 1000);

  let chart = null;
  let candleSeries = null;
  let libPromise = null;

  /** Price lines currently on the chart, so they can be torn down and redrawn. */
  let lines = [];

  /**
   * What is being shown, so refreshes do not have to be told again.
   *
   * `display` is the same symbol without its exchange prefix — the paper
   * account stores positions as "BTCUSD" where the toolbar says
   * "CRYPTO:BTCUSD", and the trade lines have to match on the account's spelling
   * or nothing is ever drawn.
   */
  let shown = { symbol: null, interval: null, display: null };

  function loadLib() {
    if (window.LightweightCharts) return Promise.resolve();
    if (libPromise) return libPromise;

    libPromise = new Promise((resolve, reject) => {
      const tag = document.createElement('script');
      tag.src = LIB;
      tag.onload = resolve;
      tag.onerror = () => reject(new Error('could not load the charting library — check your connection'));
      document.head.appendChild(tag);
    });
    return libPromise;
  }

  function build(container) {
    chart = LightweightCharts.createChart(container, {
      autoSize: true,
      layout: {
        background: { color: '#0d1117' },
        textColor: '#8b949e',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: 'rgba(255,255,255,0.04)' },
        horzLines: { color: 'rgba(255,255,255,0.04)' },
      },
      rightPriceScale: { borderColor: 'rgba(255,255,255,0.10)' },
      timeScale: {
        borderColor: 'rgba(255,255,255,0.10)',
        timeVisible: true,
        secondsVisible: false,
      },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
    });

    candleSeries = chart.addCandlestickSeries({
      upColor: '#26a69a',
      downColor: '#ef5350',
      borderUpColor: '#26a69a',
      borderDownColor: '#ef5350',
      wickUpColor: '#26a69a',
      wickDownColor: '#ef5350',
    });
  }

  /**
   * Decimals for the price axis. Gold at 4418.2 and SHIB at 0.000008 cannot
   * share a format, and Lightweight Charts will not guess.
   */
  function precisionFor(price) {
    const p = Math.abs(price);
    if (p >= 1000) return { precision: 2, minMove: 0.01 };
    if (p >= 10) return { precision: 3, minMove: 0.001 };
    if (p >= 1) return { precision: 4, minMove: 0.0001 };
    if (p >= 0.01) return { precision: 6, minMove: 0.000001 };
    return { precision: 8, minMove: 0.00000001 };
  }

  async function drawCandles(symbol, interval) {
    const params = new URLSearchParams({ symbol, interval });
    const data = await (await fetch(`/api/candles?${params}`)).json();
    if (data.error) throw new Error(data.error);

    candleSeries.applyOptions({
      priceFormat: { type: 'price', ...precisionFor(data.candles.at(-1)?.close ?? 1) },
    });

    candleSeries.setData(
      data.candles.map((c) => ({
        time: secs(c.time),
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      })),
    );

    return data;
  }

  function clearLines() {
    for (const line of lines) candleSeries.removePriceLine(line);
    lines = [];
  }

  function addLine(price, color, title, dashed = false) {
    if (!Number.isFinite(Number(price))) return;
    lines.push(
      candleSeries.createPriceLine({
        price: Number(price),
        color,
        lineWidth: 2,
        lineStyle: dashed ? LightweightCharts.LineStyle.Dashed : LightweightCharts.LineStyle.Solid,
        axisLabelVisible: true,
        title,
      }),
    );
  }

  /**
   * Put the account's levels for this symbol on the chart: whatever is open,
   * whatever is resting, and where recent trades entered and left.
   */
  function drawTrades(account, symbol) {
    clearLines();

    const mine = (row) => row.symbol === symbol;

    const positions = account.positions.filter(mine);
    const orders = account.orders.filter(mine);
    const markers = [];

    for (const p of positions) {
      const tint = p.direction === 'long' ? '#26a69a' : '#ef5350';

      addLine(p.entry_price, tint, `${p.direction} entry`);
      addLine(p.stop_price, '#ef5350', 'stop');
      if (p.target_price) addLine(p.target_price, '#26a69a', 'target');

      markers.push({
        time: secs(new Date(p.datetime_utc).getTime()),
        position: p.direction === 'long' ? 'belowBar' : 'aboveBar',
        color: tint,
        shape: p.direction === 'long' ? 'arrowUp' : 'arrowDown',
        text: `${p.direction} ${p.size}`,
      });
    }

    // A resting order is dashed — it is a price that has not happened yet.
    for (const o of orders) {
      addLine(o.entry, '#d29922', `${o.side} ${o.type}`, true);
      addLine(o.stop_price, 'rgba(239,83,80,0.55)', 'stop', true);
      if (o.target_price) addLine(o.target_price, 'rgba(38,166,154,0.55)', 'target', true);
    }

    // Closed trades stay on the chart as exit markers, so the last few
    // decisions are visible against what price did next.
    for (const t of account.journal.filter(mine).slice(0, 12)) {
      markers.push({
        time: secs(new Date(t.closed_utc).getTime()),
        position: t.direction === 'long' ? 'aboveBar' : 'belowBar',
        color: t.r_multiple >= 0 ? '#26a69a' : '#ef5350',
        shape: 'circle',
        text: `${t.exit_reason} ${t.r_multiple >= 0 ? '+' : ''}${t.r_multiple}R`,
      });
    }

    markers.sort((a, b) => a.time - b.time);
    candleSeries.setMarkers(markers);

    return { positions: positions.length, orders: orders.length };
  }

  /* ---------------- the public surface ---------------- */

  const TradeChart = {
    /** Build (or rebuild) the chart for a symbol and timeframe. */
    async show(container, symbol, interval) {
      await loadLib();

      if (!chart) build(container);
      shown = { symbol, interval, display: null };

      const data = await drawCandles(symbol, interval);
      shown.display = data.symbol;
      chart.timeScale().fitContent();
      return data;
    },

    /** Repaint the trade levels without touching the candles. */
    levels(account) {
      if (!candleSeries || !shown.display) return null;
      return drawTrades(account, shown.display);
    },

    /** Pull fresh candles for what is already on screen. */
    async refresh() {
      if (!candleSeries || !shown.symbol) return;
      await drawCandles(shown.symbol, shown.interval);
    },

    /** Tear it down when the page switches back to the TradingView widget. */
    destroy() {
      if (!chart) return;
      chart.remove();
      chart = null;
      candleSeries = null;
      lines = [];
      shown = { symbol: null, interval: null, display: null };
    },

    get live() {
      return Boolean(chart);
    },
  };

  window.TradeChart = TradeChart;
})();
