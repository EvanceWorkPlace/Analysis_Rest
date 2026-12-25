(function () {
  const cfg = JSON.parse(document.getElementById('app-config').textContent);
  const tfSel = document.getElementById('tf-select');
  cfg.timeframes.forEach((t) => tfSel.append(Fx.h('option', { value: t, selected: t === cfg.scan_timeframe ? '' : null }, t)));
  tfSel.addEventListener('change', () => Market.setTf(tfSel.value));
  const pairSel = document.getElementById('pair-select');
  pairSel.addEventListener('change', () => Market.select(pairSel.value));
  document.getElementById('scan-btn').addEventListener('click', () => Market.scan());
  document.querySelectorAll('.chart-tab').forEach((button) => button.addEventListener('click', () => {
    document.querySelectorAll('.chart-tab').forEach((tab) => {
      const active = tab === button;
      tab.classList.toggle('active', active);
      tab.setAttribute('aria-selected', String(active));
    });
    const ai = button.dataset.chartView === 'ai';
    document.getElementById('chart-view').hidden = ai;
    document.getElementById('ai-view').hidden = !ai;
    if (ai) Market.showAI();
  }));
  document.querySelectorAll('[data-chart-tool]').forEach((button) => button.addEventListener('click', () => {
    if (button.dataset.chartTool === 'reset') PriceChart.reset();
    if (button.dataset.chartTool === 'markers') {
      const active = PriceChart.toggleMarkers();
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    }
  }));
  document.querySelectorAll('[data-overlay]').forEach((button) => button.addEventListener('click', () => {
    const active = PriceChart.toggleOverlay(button.dataset.overlay);
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  }));
  document.querySelectorAll('[data-range-hours]').forEach((button) => button.addEventListener('click', () => {
    PriceChart.setRange(Number(button.dataset.rangeHours));
  }));
  document.getElementById('fullscreen-chart').addEventListener('click', () => PriceChart.toggleFullscreen());
  document.getElementById('add-manual-level').addEventListener('click', () => {
    const field = document.getElementById('manual-level-price');
    if (!Market.state.pair || !field.value || !Number.isFinite(Number(field.value))) {
      toast('Select a market and enter a valid price level.', 'warn'); return;
    }
    PriceChart.addManualLevel(Number(field.value)); field.value = '';
  });
  document.getElementById('clear-manual-levels').addEventListener('click', () => PriceChart.clearManualLevels());
  document.getElementById('market-search').addEventListener('input', () => Market.filterMarkets());
  document.getElementById('market-category').addEventListener('change', () => Market.filterMarkets());
  document.getElementById('refresh-market-catalog').addEventListener('click', () => Market.loadMarkets(true));

  const loaded = {};
  document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach((x) => x.classList.toggle('active', x === b));
    document.querySelectorAll('.panel-tab').forEach((p) => { p.hidden = p.id !== 'tab-' + b.dataset.tab; });
    const t = b.dataset.tab;
    if (t === 'backtest' && !loaded.bt) { Analysis.buildBacktestForm(); loaded.bt = 1; }
    if (t === 'validation') Analysis.loadValidationTab();
    if (t === 'trading') Trading.load();
    if (t === 'system') Analysis.loadSystem();
  }));

  async function tick() {
    document.getElementById('clock-time').textContent = Fx.sastTime(new Date());
  }
  async function session() {
    try {
      const d = await Api.get('/api/signals/status/'); const c = d.clock; const el = document.getElementById('clock-session');
      el.textContent = c.market_open ? c.session : 'Market closed'; el.className = 'chip ' + (c.market_open ? 'open' : 'closed');
    } catch (_) { /* header only */ }
  }
  tick(); setInterval(tick, 1000); session(); setInterval(session, 60000);
  Market.loadMarkets().then(() => Market.loadRanking()).then(() => {
    const pair = Market.state.pair || cfg.active_pairs[0];
    if (pair) Market.select(pair);
  });
  setInterval(() => Market.loadRanking(), 120000);
  setInterval(() => Market.refreshSelected(), 60000);
})();
