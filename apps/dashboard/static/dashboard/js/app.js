(function () {
  const cfg = JSON.parse(document.getElementById('app-config').textContent);
  const tfSel = document.getElementById('tf-select');
  cfg.timeframes.forEach((t) => tfSel.append(Fx.h('option', { value: t, selected: t === cfg.scan_timeframe ? '' : null }, t)));
  tfSel.addEventListener('change', () => Market.setTf(tfSel.value));
  document.getElementById('scan-btn').addEventListener('click', () => Market.scan());

  const loaded = {};
  document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach((x) => x.classList.toggle('active', x === b));
    document.querySelectorAll('.panel-tab').forEach((p) => { p.hidden = p.id !== 'tab-' + b.dataset.tab; });
    const t = b.dataset.tab;
    if (t === 'backtest' && !loaded.bt) { Analysis.buildBacktestForm(); loaded.bt = 1; }
    if (t === 'validation') Analysis.loadValidationTab();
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
  Market.loadRanking(); setInterval(() => Market.loadRanking(), 120000);
})();
