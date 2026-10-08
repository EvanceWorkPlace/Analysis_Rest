/* Market tab: ranked opportunities, chart, trade plan (risk ladder) and explanation panel. */
(function () {
  const { h, clear } = Fx;
  const cfg = JSON.parse(document.getElementById('app-config').textContent);
  const state = { tf: cfg.scan_timeframe, opps: [], missing: [], pair: null };

  const dirClass = (d) => (d === 'BUY' ? 'buy' : d === 'SELL' ? 'sell' : 'wait');
  const BASIS = {
    ml_calibrated_probability: 'Estimated win probability (validated ML model)',
    confluence_score_uncalibrated: 'Confluence score - how much evidence agrees. NOT a probability',
  };

  function renderRanking() {
    const list = clear(document.getElementById('rank-list'));
    document.getElementById('rank-meta').textContent = state.opps.length
      ? `${state.opps.length} pairs · ${state.tf} · as of ${state.now || ''} SAST` : '';
    if (!state.opps.length) {
      list.append(h('li', { class: 'empty' }, 'No stored signals yet. Import or ingest candles, then press "Scan market".'));
    }
    state.opps.forEach((o, i) => {
      const trade = o.direction !== 'WAIT';
      list.append(h('li', { class: 'rank-item' + (o.pair === state.pair ? ' selected' : ''), tabindex: 0, role: 'button',
        onclick: () => select(o.pair), onkeydown: (e) => { if (e.key === 'Enter') select(o.pair); } },
        h('span', { class: 'rk' }, trade ? String(i + 1) : '·'),
        h('div', { class: 'rk-main' },
          h('div', { class: 'rk-top' }, h('strong', {}, o.pair), h('span', { class: 'tag ' + dirClass(o.direction) }, o.direction)),
          h('div', { class: 'meter', title: trade ? 'Confluence score' : 'Net lean' },
            h('i', { class: dirClass(o.direction), style: `width:${trade ? o.rule_score : Math.abs(o.net_score) * 100}%` })),
          h('div', { class: 'rk-sub muted small' },
            trade ? `score ${Fx.num(o.rule_score, 0)} · R:R ${Fx.num(o.risk_reward)} · ${o.session}` : (o.gate_text || o.lean)))));
    });
    if (state.missing.length) list.append(h('li', { class: 'empty small' }, 'No signal stored for: ' + state.missing.join(', ')));
  }

  async function loadRanking() {
    try {
      const d = await Api.get('/api/signals/opportunities/' + Api.qs({ timeframe: state.tf }));
      state.opps = d.opportunities; state.missing = d.missing; state.now = d.now_sast;
      renderRanking();
      if (!state.pair && state.opps.length) select(state.opps[0].pair);
    } catch (e) { toast(e.message, 'error'); }
  }

  function ladder(sig) {
    const rr = sig.risk_reward, risk = cfg.risk_zar, reward = risk * rr;
    const dec = (v) => Fx.price(v, sig.pair);
    const rewardH = Math.max(36, 220 * rr / (rr + 1)), riskH = Math.max(36, 220 / (rr + 1));
    const seg = (cls, hgt, label, price, zar) => h('div', { class: 'seg ' + cls, style: `height:${hgt}px` },
      h('span', {}, label), h('b', {}, price), h('em', {}, zar));
    const target = seg('target', rewardH, 'Target', dec(sig.take_profit), '+' + Fx.zar(reward));
    const stop = seg('stop', riskH, 'Stop', dec(sig.stop_loss), '−' + Fx.zar(risk));
    const entry = h('div', { class: 'entry-row' }, h('span', {}, 'Entry (next bar open)'), h('b', {}, '≈ ' + dec(sig.entry)));
    return h('div', { class: 'ladder' }, ...(sig.direction === 'BUY' ? [target, entry, stop] : [stop, entry, target]));
  }

  function row(k, v) { return h('div', { class: 'kv' }, h('span', {}, k), h('b', {}, v)); }

  function renderTicket(sig) {
    const box = clear(document.getElementById('ticket'));
    box.append(h('h2', {}, 'Trade plan'));
    const trade = sig.direction !== 'WAIT';
    box.append(h('div', { class: 'verdict ' + dirClass(sig.direction) },
      h('span', {}, sig.pair + ' · ' + sig.timeframe), h('strong', {}, sig.direction)));
    if (!trade) {
      box.append(h('p', {}, sig.gate_text || 'No qualifying setup.'));
      box.append(row('Evidence leans', sig.lean), row('Net score', Fx.num(sig.net_score, 2)));
      return;
    }
    box.append(ladder(sig));
    box.append(h('p', { class: 'muted small' }, `Amounts assume R${cfg.risk_zar.toLocaleString('en-ZA')} risked per trade. Reward applies only if the target is reached; spread is an assumed value.`));
    box.append(row('Risk : reward', '1 : ' + Fx.num(sig.risk_reward)), row('Stop distance', Fx.num(sig.risk_pips, 0) + ' pips'));
    box.append(h('div', { class: 'conf' },
      h('span', {}, 'Confidence'), h('b', {}, Fx.num(sig.confidence, 0) + ' / 100'),
      h('small', {}, BASIS[sig.confidence_basis] || '')));
    const hist = sig.history || {};
    const dur = sig.expected_minutes != null
      ? `~${Fx.duration(sig.expected_minutes)} typical (median of ${hist.trades} past trades), up to ${Fx.duration(sig.max_minutes)}`
      : `Unknown - no measured history yet. The trade is closed after ${Fx.duration(sig.max_minutes)} at most.`;
    box.append(row('Estimated duration', dur));
    box.append(row('Session', sig.session));
    box.append(row('ML filter', sig.ml && sig.ml.available ? `P ${Fx.num(sig.ml.probability * 100, 0)}% (threshold ${Fx.num(sig.ml.threshold * 100, 0)}%)` : 'No approved model'));
    if (hist.available) box.append(row('Backtest history', `${hist.trades} trades · decided win rate ${Fx.pct(hist.decided_win_rate)} · expectancy ${Fx.num(hist.expectancy_r, 2)} R`));
    else box.append(row('Backtest history', hist.reason || 'Unavailable'));
  }

  function renderStrip(sig) {
    const el = clear(document.getElementById('signal-strip'));
    const comps = sig.components || {};
    Object.entries(comps).forEach(([k, v]) => {
      el.append(h('div', { class: 'comp' }, h('span', {}, k),
        h('div', { class: 'bar' }, h('i', { class: v >= 0 ? 'buy' : 'sell', style: `width:${Math.min(100, Math.abs(v) * 100)}%;${v >= 0 ? 'left:50%' : 'right:50%'}` })),
        h('b', {}, (v >= 0 ? '+' : '') + Fx.num(v, 2))));
    });
    el.append(h('div', { class: 'comp mtf' }, h('span', {}, 'bar closed'), h('b', {}, Fx.sast(sig.bar_close_time) + ' SAST')));
  }

  const list = (items) => items && items.length ? h('ul', {}, items.map((x) => h('li', {}, x))) : h('p', { class: 'muted small' }, 'None.');
  function section(title, body) { return h('section', {}, h('h3', {}, title), body); }

  async function loadExplanation(opp, fresh) {
    const box = clear(document.getElementById('explain'));
    box.append(h('h2', {}, 'Analyst explanation'));
    if (!opp) { box.append(h('p', { class: 'muted' }, 'Press "Scan market" to store this signal; the explanation attaches to a stored signal.')); return; }
    box.append(h('p', { class: 'muted' }, 'Reading the evidence…'));
    try {
      const d = await Api.get(`/api/ai/signals/${opp.id}/explanation/` + (fresh ? '?refresh=1' : ''));
      if (state.pair !== opp.pair) return;
      const e = d.explanation; clear(box);
      box.append(h('h2', {}, 'Analyst explanation'),
        h('span', { class: 'src ' + d.source }, d.source === 'llm' ? 'AI-written text' : 'Rule-based text'),
        h('p', { class: 'note' }, d.banner),
        h('p', { class: 'summary' }, e.summary),
        section('Candlestick', h('p', {}, e.candlestick_explanation)),
        section('Market structure', h('p', {}, e.market_structure)),
        section('Confluence', h('p', {}, e.confluence_analysis)),
        section('Conflicting signals', list(e.conflicts)),
        section('Risks', list(e.risks)),
        section('What would confirm it', list(e.confirmation_needed)),
        section('What would invalidate it', list(e.invalidation_conditions)),
        section('How the decision is made', h('p', {}, e.reasoning)),
        h('button', { class: 'btn small', onclick: () => loadExplanation(opp, true) }, 'Regenerate'));
    } catch (err) { clear(box).append(h('h2', {}, 'Analyst explanation'), h('p', { class: 'error' }, err.message)); }
  }

  async function select(pair) {
    state.pair = pair; renderRanking();
    document.getElementById('chart-title').textContent = pair + ' · ' + state.tf;
    try {
      const data = await Api.get('/api/signals/chart/' + Api.qs({ pair, timeframe: state.tf, limit: 250 }));
      PriceChart.render(data); renderTicket(data.signal); renderStrip(data.signal);
      const opp = state.opps.find((o) => o.pair === pair);
      loadExplanation(opp && opp.bar_close_time === data.signal.bar_close_time ? opp : (opp || null));
    } catch (e) {
      clear(document.getElementById('ticket')).append(h('h2', {}, 'Trade plan'), h('p', { class: 'error' }, e.message));
    }
  }

  async function scan() {
    const btn = document.getElementById('scan-btn'); btn.disabled = true; btn.textContent = 'Scanning…';
    try {
      const d = await Api.post('/api/signals/scan/', { timeframe: state.tf });
      const errs = Object.keys(d.errors);
      toast(`Scanned ${d.scanned} pairs` + (errs.length ? ` · ${errs.length} without enough data` : ''), errs.length ? 'warn' : 'ok');
      await loadRanking();
      if (state.pair) select(state.pair);
    } catch (e) { toast(e.message, 'error'); } finally { btn.disabled = false; btn.textContent = 'Scan market'; }
  }

  window.Market = { state, loadRanking, scan, select, setTf(tf) { state.tf = tf; state.pair = null; loadRanking(); } };
})();
