/* Candlestick chart (TradingView lightweight-charts v4, pinned). Times shown in SAST. */
(function () {
  let chart, candles, lines = [], priceLines = [];
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

  function ensure() {
    const el = document.getElementById('chart');
    if (chart) return;
    chart = LightweightCharts.createChart(el, {
      autoSize: true,
      layout: { background: { color: css('--panel') }, textColor: css('--ink-2'), fontFamily: 'IBM Plex Sans, system-ui, sans-serif' },
      grid: { vertLines: { color: css('--line-soft') }, horzLines: { color: css('--line-soft') } },
      rightPriceScale: { borderColor: css('--line') },
      timeScale: { borderColor: css('--line'), timeVisible: true, secondsVisible: false,
        tickMarkFormatter: (t, type) => (type >= 3 ? Fx.sastTime(t).slice(0, 5) : Fx.sastDay(t)) },
      localization: { timeFormatter: (t) => Fx.sast(t) + ' SAST' },
      crosshair: { mode: 0 },
    });
    candles = chart.addCandlestickSeries({
      upColor: css('--buy'), downColor: css('--sell'), borderVisible: false,
      wickUpColor: css('--buy'), wickDownColor: css('--sell'),
    });
  }

  window.PriceChart = {
    render(data) {
      ensure();
      const pair = data.pair, sig = data.signal;
      candles.setData(data.candles);
      lines.forEach((s) => chart.removeSeries(s)); lines = [];
      const style = { ema20: ['#1F4E79', 1], ema50: ['#9A6B00', 1], ema200: ['#5B6B78', 2] };
      for (const [k, [color, w]] of Object.entries(style)) {
        const s = chart.addLineSeries({ color, lineWidth: w, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
        s.setData(data.overlays[k]); lines.push(s);
      }
      priceLines.forEach((p) => candles.removePriceLine(p)); priceLines = [];
      const add = (price, color, title, dash) => priceLines.push(candles.createPriceLine({ price, color, lineWidth: 1, lineStyle: dash ? 2 : 0, axisLabelVisible: true, title }));
      if (sig.direction !== 'WAIT') {
        add(sig.entry, css('--ink'), 'Entry', true);
        add(sig.stop_loss, css('--sell'), 'Stop');
        add(sig.take_profit, css('--buy'), 'Target');
      }
      const marks = data.markers.map((m) => ({
        time: m.time, position: m.dir > 0 ? 'belowBar' : 'aboveBar', shape: m.dir > 0 ? 'arrowUp' : 'arrowDown',
        color: m.kind === 'pattern' ? css('--accent') : m.kind === 'sweep' ? css('--gold') : css('--ink-2'), text: m.text,
      })).sort((a, b) => a.time - b.time);
      candles.setMarkers(marks);
      chart.timeScale().fitContent();
      const legend = document.getElementById('chart-legend'); Fx.clear(legend);
      [['EMA 20', '#1F4E79'], ['EMA 50', '#9A6B00'], ['EMA 200', '#5B6B78']].forEach(([n, c]) =>
        legend.append(Fx.h('span', { class: 'lg' }, Fx.h('i', { style: 'background:' + c }), n)));
    },
  };
})();
