/* Backtest, validation, forward-test, ML and system tabs. */
(function () {
  const { h, clear } = Fx;
  const cfg = JSON.parse(document.getElementById('app-config').textContent);
  const sel = (id, opts, val) => h('select', { id }, opts.map((o) => h('option', { value: o, selected: o === val ? '' : null }, o)));
  const field = (label, el) => h('label', {}, label, el);
  const input = (id, val, extra) => h('input', Object.assign({ id, value: val, inputmode: 'decimal' }, extra || {}));
  const stat = (k, v, cls) => h('div', { class: 'stat ' + (cls || '') }, h('span', {}, k), h('b', {}, v));

  function equitySvg(points, key) {
    const W = 640, H = 140, P = 6;
    if (!points.length) return h('p', { class: 'muted' }, 'No trades.');
    const ys = points.map((p) => p[key]); const lo = Math.min(...ys, key === 'cum_r' ? 0 : ys[0]), hi = Math.max(...ys, key === 'cum_r' ? 0 : ys[0]);
    const span = hi - lo || 1; const x = (i) => P + (i / Math.max(1, points.length - 1)) * (W - 2 * P); const y = (v) => H - P - ((v - lo) / span) * (H - 2 * P);
    const ns = 'http://www.w3.org/2000/svg'; const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.setAttribute('class', 'equity'); svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', 'Equity curve');
    const line = document.createElementNS(ns, 'polyline'); line.setAttribute('points', points.map((p, i) => `${x(i)},${y(p[key])}`).join(' '));
    line.setAttribute('fill', 'none'); line.setAttribute('stroke', '#1F4E79'); line.setAttribute('stroke-width', '2'); svg.append(line);
    return svg;
  }

  function metricsGrid(m, risk) {
    if (!m.trades) return h('p', { class: 'muted' }, m.note || 'No completed trades.');
    const ci = m.expectancy_ci95_r ? `95% CI ${Fx.num(m.expectancy_ci95_r[0], 2)} to ${Fx.num(m.expectancy_ci95_r[1], 2)}` : 'too few trades for a CI';
    return h('div', { class: 'stats' },
      stat('Trades', m.trades), stat('Decided win rate', Fx.pct(m.decided_win_rate)), stat('Break-even rate', Fx.pct(m.breakeven_decided_win_rate)),
      stat('Timeouts', Fx.pct(m.timeout_rate)), stat('Expectancy', Fx.num(m.expectancy_r, 3) + ' R', m.expectancy_r > 0 ? 'good' : 'bad'),
      stat('Expectancy ' + ci, ''), stat('Profit factor', Fx.num(m.profit_factor)), stat('Net result', Fx.zar(m.total_zar), m.total_zar >= 0 ? 'good' : 'bad'),
      stat('Max drawdown', Fx.zar(m.max_drawdown_zar) + ' (' + Fx.pct(m.max_drawdown_pct) + ')'), stat('Longest losing streak', m.longest_losing_streak),
      stat('Typical hold', Fx.num(m.median_bars_held, 0) + ' bars'), stat('t-statistic', Fx.num(m.t_stat, 2)));
  }

  function table(head, rows) {
    return h('div', { class: 'tscroll' }, h('table', {}, h('thead', {}, h('tr', {}, head.map((x) => h('th', {}, x)))), h('tbody', {}, rows.map((r) => h('tr', {}, r.map((c) => h('td', {}, c)))))));
  }

  function buildBacktestForm() {
    const f = clear(document.getElementById('bt-form'));
    f.append(field('Pair', sel('bt-pair', cfg.pairs, cfg.active_pairs[0])), field('Timeframe', sel('bt-tf', cfg.timeframes, cfg.scan_timeframe)),
      field('Spread (pips, blank = default)', input('bt-spread', '')), field('Entry threshold', input('bt-thr', '0.35')),
      field('Target R:R', input('bt-rr', '2.0')), field('Max hold (bars)', input('bt-hold', '48')),
      h('button', { class: 'btn primary', id: 'bt-run', onclick: runBacktest }, 'Run backtest'));
  }

  async function runBacktest() {
    const b = document.getElementById('bt-run'); b.disabled = true; b.textContent = 'Running…';
    const body = { pair: bt('pair'), timeframe: bt('tf'), spread_pips: bt('spread'), entry_threshold: bt('thr'), target_rr: bt('rr'), max_hold_bars: bt('hold') };
    function bt(k) { return document.getElementById('bt-' + k).value; }
    try {
      const run = await Api.post('/api/backtests/', body);
      const d = await Api.get('/api/backtests/' + run.id + '/');
      const out = clear(document.getElementById('bt-out'));
      out.append(h('p', { class: 'muted small' }, `${d.pair} ${d.timeframe} · ${d.bars} bars · spread assumed ${d.spread_pips} pips · R${d.risk_per_trade_zar} risked per trade`));
      out.append(metricsGrid(d.metrics, d.risk_per_trade_zar), h('h3', {}, 'Equity (cumulative R)'), equitySvg(d.equity, 'cum_r'));
      if (d.stability.length) out.append(h('h3', {}, 'Stability across time slices'), table(['From', 'To', 'Trades', 'Win rate', 'Expectancy (R)'],
        d.stability.map((s) => [Fx.sast(s.from), Fx.sast(s.to), s.trades, Fx.pct(s.win_rate), Fx.num(s.expectancy_r, 3)])));
      const sess = Object.entries(d.by_session).filter(([, m]) => m.trades);
      if (sess.length) out.append(h('h3', {}, 'By session'), table(['Session', 'Trades', 'Decided win rate', 'Expectancy (R)'], sess.map(([k, m]) => [k, m.trades, Fx.pct(m.decided_win_rate), Fx.num(m.expectancy_r, 3)])));
      out.append(h('h3', {}, 'Recent trades (SAST)'), table(['Entry', 'Dir', 'Result', 'R', 'ZAR', 'Bars'],
        d.trades.slice(-100).reverse().map((t) => [Fx.sast(t.entry_time), t.direction, t.result, Fx.num(t.r_multiple, 2), Fx.zar(t.pnl_zar), t.bars_held])));
      out.append(h('h3', {}, 'Assumptions'), h('ul', {}, d.assumptions.map((a) => h('li', {}, a))));
    } catch (e) { toast(e.message, 'error'); } finally { b.disabled = false; b.textContent = 'Run backtest'; }
  }

  function matrix(r) {
    const cell = (cls, name, n, desc) => h('div', { class: 'cm ' + cls, title: desc }, h('span', {}, name), h('b', {}, n.toLocaleString('en-ZA')));
    return h('div', { class: 'cmgrid' }, h('div', { class: 'cmh' }), h('div', { class: 'cmh' }, 'A winning trade existed'), h('div', { class: 'cmh' }, 'No winning trade'),
      h('div', { class: 'cmh' }, 'BUY / SELL'), cell('tp', 'True positive', r.tp), cell('fp', 'False positive', r.fp),
      h('div', { class: 'cmh' }, 'WAIT'), cell('fn', 'False negative', r.fn), cell('tn', 'True negative', r.tn));
  }

  function buildValidationForm() {
    const f = clear(document.getElementById('val-form'));
    f.append(field('Pair', sel('val-pair', cfg.pairs, cfg.active_pairs[0])), field('Timeframe', sel('val-tf', cfg.timeframes, cfg.scan_timeframe)),
      h('button', { class: 'btn primary', id: 'val-run', onclick: runValidation }, 'Run validation'));
  }

  function showValidation(run) {
    const out = clear(document.getElementById('val-out'));
    if (!run) { out.append(h('p', { class: 'muted' }, 'No validation has been run yet.')); return; }
    const r = run.result;
    out.append(h('p', { class: 'muted small' }, `${run.pair} ${run.timeframe} · ${Fx.sast(run.period_from)} to ${Fx.sast(run.period_to)} SAST · ${r.total} bars evaluated`),
      matrix(r),
      h('div', { class: 'stats' }, stat('Precision', Fx.ratio(r.precision)), stat('Break-even precision', Fx.ratio(r.breakeven_precision), r.beats_breakeven ? 'good' : 'bad'),
        stat('Recall', Fx.ratio(r.recall)), stat('Specificity', Fx.ratio(r.specificity)), stat('Accuracy', Fx.ratio(r.accuracy)), stat('F1', Fx.num(r.f1, 3)),
        stat('MCC', Fx.num(r.mcc, 3)), stat('Opportunity base rate', Fx.ratio(r.opportunity_base_rate)), stat('Precision lift', Fx.num(r.precision_lift, 2) + '×'),
        stat('Signals that timed out', Fx.ratio(r.signals_timeout_rate)), stat('Signals profitable at exit', Fx.ratio(r.signals_profitable_rate))),
      h('p', { class: 'muted small' }, r.beats_breakeven ? 'Precision exceeds the break-even level for this reward:risk.' : 'Precision does not exceed break-even: on these bars the rules would not have made money after the assumed costs.'),
      h('details', {}, h('summary', {}, 'How TP / FP / TN / FN are defined'), h('ul', {}, Object.entries(run.definitions).map(([k, v]) => h('li', {}, h('b', {}, k.replace('_', ' ') + ': '), v)))));
  }

  async function runValidation() {
    const b = document.getElementById('val-run'); b.disabled = true; b.textContent = 'Running…';
    try { showValidation(await Api.post('/api/validation/run/', { pair: document.getElementById('val-pair').value, timeframe: document.getElementById('val-tf').value })); loadForward(); }
    catch (e) { toast(e.message, 'error'); } finally { b.disabled = false; b.textContent = 'Run validation'; }
  }

  async function loadForward() {
    const out = clear(document.getElementById('fwd-out'));
    try {
      const d = await Api.get('/api/validation/forward/'); const r = d.resolved || {};
      out.append(h('div', { class: 'stats' }, stat('Target hit', r.TP || 0), stat('Stop hit', r.SL || 0), stat('Timed out', r.TIMEOUT || 0), stat('Still pending', d.pending),
        stat('Decided win rate', Fx.pct(d.decided_win_rate))), h('p', { class: 'muted small' }, d.note));
    } catch (e) { out.append(h('p', { class: 'error' }, e.message)); }
  }

  async function loadML() {
    const out = clear(document.getElementById('ml-out'));
    try {
      const d = await Api.get('/api/ml/models/');
      out.append(h('p', { class: 'muted small' }, 'Training needs at least 400 labelled setups, then must pass out-of-sample checks before a model is used. Candle count alone is not the setup count.'));
      if (!d.models.length) {
        out.append(h('p', { class: 'muted' }, 'No training run recorded. After importing sufficient candle history, run `python manage.py train_model --timeframe 1h`. No ML probability is used until a model is approved.'));
        return;
      }
      out.append(table(['Model', 'Training setups', 'Approved', 'Active', 'Test AUC', 'Test setups', 'Why not approved'], d.models.map((m) => [m.name, m.report.samples ?? '—', m.approved ? 'yes' : 'no', m.active ? 'yes' : '',
        m.report.test ? Fx.num(m.report.test.roc_auc, 3) : '—', m.report.test ? m.report.test.n : '—', (m.report.reasons || []).join(' ')])));
    } catch (e) { out.append(h('p', { class: 'error' }, e.message)); }
  }

  async function loadSystem() {
    try {
      const d = await Api.get('/api/signals/status/');
      const s = clear(document.getElementById('sessions-out'));
      s.append(table(['Session', 'Opens (SAST)', 'Closes (SAST)'], Object.entries(d.session_windows_sast).map(([k, v]) => [k, v[0], v[1]])),
        h('p', { class: 'muted small' }, `Now: ${d.clock.sast} SAST · ${d.clock.session}${d.clock.market_open ? '' : ' · market closed'}. Session hours are approximate and shift about an hour with northern-hemisphere daylight saving.`));
      const q = clear(document.getElementById('data-out'));
      q.append(table(['Pair', 'Candles', 'Latest bar (SAST)', 'Age (bars)', 'Status'], d.data.map((x) => [x.pair, x.count, x.last ? Fx.sast(x.last) : '—', x.age_in_bars != null ? Fx.num(x.age_in_bars, 1) : '—',
        !x.count ? 'No data' : x.stale ? 'Stale' : x.usable ? 'OK' : 'Too little history'])),
        h('p', { class: 'muted small' }, d.ml.note + ' LLM provider: ' + d.llm_provider + '.'),
        h('p', { class: 'muted small' }, `Price feeds configured: Twelve Data ${d.market_data.twelvedata_configured ? 'yes' : 'no (TWELVE_DATA_API_KEY)'} · Deriv ${d.market_data.deriv_configured ? 'numeric app ID set' : 'missing or invalid DERIV_APP_ID (numeric ID required)'}.`));
    } catch (e) { toast(e.message, 'error'); }
  }

  async function loadValidationTab() {
    buildValidationForm(); loadForward(); loadML();
    try { showValidation((await Api.get('/api/validation/latest/')).run); } catch (e) { toast(e.message, 'error'); }
  }

  window.Analysis = { buildBacktestForm, loadValidationTab, loadSystem };
})();
