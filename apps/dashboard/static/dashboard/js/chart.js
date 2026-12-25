/* Candlestick chart (TradingView lightweight-charts v4, pinned). Times shown in SAST. */
(function () {
  let chart, candles, lines = [], priceLines = [], manualLines = [], lastKey = null, latestTime = null, markers = [];
  const visibility = { ema20: true, ema50: true, ema200: true, bb: false, markers: true };
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

  function ensure() {
    const el = document.getElementById('chart');
    if (chart) return;
    chart = LightweightCharts.createChart(el, {
      autoSize: true,
      layout: { background: { color: css('--chart-bg') }, textColor: css('--chart-text'), fontFamily: 'Aptos, Segoe UI, system-ui, sans-serif' },
      grid: { vertLines: { color: css('--chart-grid') }, horzLines: { color: css('--chart-grid') } },
      rightPriceScale: { borderColor: css('--chart-grid') },
      timeScale: { borderColor: css('--chart-grid'), timeVisible: true, secondsVisible: false,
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
      latestTime = data.candles.length ? data.candles[data.candles.length - 1].time : null;
      lines.forEach(([, s]) => chart.removeSeries(s)); lines = [];
      const style = { ema20: ['#1F4E79', 1], ema50: ['#9A6B00', 1], ema200: ['#5B6B78', 2],
        bb_upper: ['#7A8791', 1], bb_lower: ['#7A8791', 1] };
      for (const [k, [color, w]] of Object.entries(style)) {
        const key = k.startsWith('bb_') ? 'bb' : k;
        const s = chart.addLineSeries({ color, lineWidth: w, visible: visibility[key], priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
        s.setData(data.overlays[k]); lines.push([k, s]);
      }
      priceLines.forEach((p) => candles.removePriceLine(p)); priceLines = [];
      const add = (price, color, title, dash) => priceLines.push(candles.createPriceLine({ price, color, lineWidth: 1, lineStyle: dash ? 2 : 0, axisLabelVisible: true, title }));
      if (sig.direction !== 'WAIT') {
        add(sig.entry, css('--ink'), 'Entry', true);
        add(sig.stop_loss, css('--sell'), 'Stop');
        add(sig.take_profit, css('--buy'), 'Target');
      }
      markers = data.markers.map((m) => ({
        time: m.time, position: m.dir > 0 ? 'belowBar' : 'aboveBar', shape: m.dir > 0 ? 'arrowUp' : 'arrowDown',
        color: m.kind === 'pattern' ? css('--accent') : m.kind === 'sweep' ? css('--gold') : css('--ink-2'), text: m.text,
      })).sort((a, b) => a.time - b.time);
      candles.setMarkers(visibility.markers ? markers : []);
      const key = pair + ':' + data.timeframe;
      if (key !== lastKey) chart.timeScale().fitContent();
      lastKey = key;
      const legend = document.getElementById('chart-legend'); Fx.clear(legend);
      [['EMA 20', '#1F4E79'], ['EMA 50', '#9A6B00'], ['EMA 200', '#5B6B78']].forEach(([n, c]) =>
        legend.append(Fx.h('span', { class: 'lg' }, Fx.h('i', { style: 'background:' + c }), n)));
    },
    reset() { if (chart) chart.timeScale().fitContent(); },
    toggleOverlay(name) {
      visibility[name] = !visibility[name];
      lines.filter(([key]) => name === 'bb' ? key.startsWith('bb_') : key === name)
        .forEach(([, series]) => series.applyOptions({ visible: visibility[name] }));
      return visibility[name];
    },
    setRange(hours) {
      if (!chart || latestTime == null) return;
      chart.timeScale().setVisibleRange({ from: latestTime - hours * 3600, to: latestTime });
    },
    toggleMarkers() {
      visibility.markers = !visibility.markers;
      if (candles) candles.setMarkers(visibility.markers ? markers : []);
      return visibility.markers;
    },
    addManualLevel(price) {
      ensure();
      const palette = ['#E4B950', '#5CC8A1', '#6EA8FE', '#EC8E70'];
      const color = palette[manualLines.length % palette.length];
      manualLines.push(candles.createPriceLine({ price, color, lineWidth: 1, lineStyle: 2,
        axisLabelVisible: true, title: 'Manual level' }));
    },
    clearManualLevels() {
      manualLines.forEach((line) => candles.removePriceLine(line));
      manualLines = [];
    },
    async toggleFullscreen() {
      const container = document.querySelector('.chart-card');
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await container.requestFullscreen();
      } catch (_) { toast('Fullscreen is unavailable in this browser.', 'warn'); }
    },
  };
  document.addEventListener('fullscreenchange', () => {
    const button = document.getElementById('fullscreen-chart');
    const active = Boolean(document.fullscreenElement);
    button.textContent = active ? 'Exit full screen' : 'Full screen';
    if (chart) requestAnimationFrame(() => chart.applyOptions({ width: document.getElementById('chart').clientWidth,
      height: document.getElementById('chart').clientHeight }));
  });
})();
